"""SQLite storage. Schema — docs/3-architecture.md, section 2."""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

SCHEMA_V1 = """
create table subject (
  id integer primary key, name text not null, plan_text text default '',
  vibe text default '', lang text default 'en'
);
create table material (
  id integer primary key, subject_id integer not null references subject(id) on delete cascade,
  kind text not null, path text not null, title text not null, opener text default 'reader',
  file_hash text, status text not null default 'loaded', error text,
  added_at real default (unixepoch('subsec'))
);
create table section (
  id integer primary key, material_id integer not null references material(id) on delete cascade,
  parent_id integer references section(id) on delete cascade,
  title text not null, level integer default 1, page_from integer not null, page_to integer not null,
  ord integer not null, summary text default '', status text not null default 'open',
  source text not null, markup text not null default 'none'
);
create table chunk (
  id integer primary key, section_id integer not null references section(id) on delete cascade,
  page integer not null, text text not null, tokens integer not null, emb_row integer
);
create table term (
  id integer primary key, section_id integer not null references section(id) on delete cascade,
  term text not null, weight real not null, source text not null default 'title'
);
create table edge_sim (
  a integer not null references section(id) on delete cascade,
  b integer not null references section(id) on delete cascade,
  kind text not null, weight real not null, primary key (a, b, kind)
);
create table progress (
  material_id integer primary key references material(id) on delete cascade,
  last_page integer, last_section_id integer, updated_at real
);
create table task (
  id integer primary key, material_id integer not null references material(id) on delete cascade,
  section_id integer references section(id) on delete set null, label text not null, page integer,
  bbox text, status text not null default 'todo', marked_by text, done_at real
);
create table reading (
  id integer primary key, material_id integer not null references material(id) on delete cascade,
  section_id integer, page integer, ts_from real, ts_to real
);
create table event (
  id integer primary key, ts real not null, type text not null, context_kind text,
  context_text_hash text, section_id integer, candidates_json text, policy text,
  chosen_prob real, shadow_json text, outcome text, engaged_min real, synthetic integer default 0
);
create table setting (key text primary key, value text);
create table job (
  id integer primary key, kind text not null, target_id integer, step text,
  done integer default 0, total integer default 0, error text,
  created_at real default (unixepoch('subsec'))
);
create index chunk_section on chunk(section_id);
create index section_material on section(material_id);
create index term_section on term(section_id);
"""

SCHEMA_V2 = """
alter table material add column homework integer not null default 0;
alter table section add column markup_model_id text;
alter table section add column markup_prompt_version integer;
alter table section add column markup_updated_at real;
alter table section add column markup_error text;
alter table term add column origin text;
update term set origin = lower(trim(term));
alter table task add column import_key text;
create unique index task_import on task(material_id, import_key) where import_key is not null;
create table section_topic (
  section_id integer not null references section(id) on delete cascade, topic text not null,
  primary key(section_id, topic)
);
create table skill (id integer primary key, name text not null unique);
create table section_skill (
  section_id integer not null references section(id) on delete cascade,
  skill_id integer not null references skill(id), q real,
  primary key(section_id, skill_id)
);
create table subject_question (
  id integer primary key, subject_id integer not null references subject(id) on delete cascade,
  question text not null, answer text, status text not null default 'open',
  unique(subject_id, question)
);
create table markup_job_section (
  job_id integer not null references job(id) on delete cascade,
  section_id integer not null references section(id) on delete cascade,
  state text not null default 'queued', attempts integer not null default 0, error text,
  primary key(job_id, section_id)
);
create unique index active_material_markup on job(target_id)
  where kind = 'markup' and step in ('queued', 'working');
"""

# section.kind: null = the title rule decides (Index, Contents... are service); 'content' or 'service' is the
# user's choice from the hub and is never overridden. A service section stays in the reader with no chunks.
SCHEMA_V3 = """
alter table section add column kind text check (kind in ('content', 'service'));
"""

# section.path: the titles above a leaf of the table of contents ("Grundlagen › Rechensysteme"), so a bare
# "Definition" is embedded and marked up with its chapter (2026-12-10).
SCHEMA_V4 = """
alter table section add column path text not null default '';
"""

# The vibe of a subject as a description of how it is studied (owner, 2026-12-11): written by the model or by the
# person ('user': the model never overwrites it); its vector lives in the index (vibes.npy), not here.
SCHEMA_V5 = """
alter table subject add column vibe_text text not null default '';
alter table subject add column vibe_source text not null default '';
"""

# section.overview: the markup model says the section only introduces or lists what others explain (docs/bugs.md
# #72): it stays in search and the reader, and is no hook's target unless section.kind says 'content'.
SCHEMA_V6 = """
alter table section add column overview integer not null default 0;
"""

# task_link: a homework task and the course sections it practises, nearest first (owner, 2026-12-11; computed by
# library/homework_links.py from the task's text, rank 1 is the task's chapter).
SCHEMA_V7 = """
create table task_link (
  task_id integer not null references task(id) on delete cascade,
  section_id integer not null references section(id) on delete cascade,
  rank integer not null, score real not null,
  primary key(task_id, section_id)
);
"""

MIGRATIONS = [SCHEMA_V1, SCHEMA_V2, SCHEMA_V3, SCHEMA_V4, SCHEMA_V5, SCHEMA_V6, SCHEMA_V7]


def data_dir() -> Path:
    d = Path(os.environ.get("MOST_DATA_DIR") or Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Most")
    d.mkdir(parents=True, exist_ok=True)
    return d


def open_db(path: Path | None = None) -> sqlite3.Connection:
    path = Path(path or data_dir() / "most.db")
    con = sqlite3.connect(path, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("pragma foreign_keys = on")
    con.execute("pragma journal_mode = wal")
    version = con.execute("pragma user_version").fetchone()[0]
    if version < len(MIGRATIONS):
        try:
            with con:
                con.execute("begin immediate")
                version = con.execute("pragma user_version").fetchone()[0]
                for i, script in enumerate(MIGRATIONS[version:], start=version + 1):
                    for statement in script.split(";"):
                        if statement.strip():
                            con.execute(statement)
                    con.execute(f"pragma user_version = {i}")
        except sqlite3.Error:
            con.close()
            raise
    return con
