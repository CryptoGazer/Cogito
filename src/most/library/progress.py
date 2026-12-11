"""Where the person is in their materials (A4, TASKS item 6): the reader reports pages, the engine reads
ProgressState from the database — the section read now, sections read lately, sections with open tasks —
together with the "I'm here" marks.

Tables (store/db.py, V1): progress = the last page per material; reading = visits, one row per stay
in a section (a pause of VISIT_GAP_S or a new section starts another).
"""
from __future__ import annotations

import sqlite3
import time
from functools import lru_cache
from pathlib import Path

from most.engine.progress import ProgressState

RECENT_DAYS = 7          # reading older than this is neither "current" nor "recent"
VISIT_GAP_S = 30 * 60    # a pause longer than this starts a new visit


def section_at(db: sqlite3.Connection, material_id: int, page: int) -> int | None:
    """The last section that starts on or before the page (as tasks on shared pages)."""
    row = db.execute("select id from section where material_id = ? and page_from <= ? "
                     "order by page_from desc, ord desc limit 1", (material_id, page)).fetchone()
    return row[0] if row else None


@lru_cache(maxsize=64)
def _pdf_pages(path: str, mtime: float) -> int:
    import pymupdf

    with pymupdf.open(path) as doc:
        return doc.page_count


def last_page(db: sqlite3.Connection, material_id: int) -> int | None:
    """The material's last page: of the PDF itself (its last section may end before it), else the end of its last
    section (a text file counts lines); None when neither is known."""
    row = db.execute("select kind, path from material where id = ?", (material_id,)).fetchone()
    if row and row[0] == "pdf" and row[1] and Path(row[1]).is_file():
        return _pdf_pages(row[1], Path(row[1]).stat().st_mtime)
    end = db.execute("select max(page_to) from section where material_id = ?", (material_id,)).fetchone()
    return end[0] if end else None


def record_page(db: sqlite3.Connection, material_id: int, page: int, now: float | None = None) -> int | None:
    """The reader shows `page` of the material: update the last place and the visit. Returns the section id."""
    if not db.execute("select 1 from material where id = ?", (material_id,)).fetchone():
        raise LookupError(f"no material {material_id}")
    end = last_page(db, material_id)
    if end is not None and page > end:  # docs/bugs.md #55: no visit to a page the book does not have
        raise ValueError(f"page {page} is past the last page ({end})")
    now = time.time() if now is None else now
    sid = section_at(db, material_id, page)
    db.execute("insert into progress(material_id, last_page, last_section_id, updated_at) values (?, ?, ?, ?) "
               "on conflict(material_id) do update set last_page = excluded.last_page, "
               "last_section_id = excluded.last_section_id, updated_at = excluded.updated_at",
               (material_id, page, sid, now))
    # The last visit of any book (docs/bugs.md #54): only it can go on. Time in another book is not the time of an
    # earlier visit here; a switch closes the visit on screen at the moment of the switch.
    last = db.execute("select id, material_id, section_id, ts_to from reading order by id desc limit 1").fetchone()
    recent = last is not None and 0 <= now - last[3] <= VISIT_GAP_S
    if recent and last[1] == material_id and last[2] == sid:
        db.execute("update reading set page = ?, ts_to = ? where id = ?", (page, now, last[0]))
    else:
        if recent:
            db.execute("update reading set ts_to = ? where id = ?", (now, last[0]))
        db.execute("insert into reading(material_id, section_id, page, ts_from, ts_to) values (?, ?, ?, ?, ?)",
                   (material_id, sid, page, now, now))
    db.commit()
    return sid


def progress_state(db: sqlite3.Connection, picked: frozenset[int], now: float | None = None) -> ProgressState:
    now = time.time() if now is None else now
    since = now - RECENT_DAYS * 86400
    row = db.execute("select last_section_id from progress where updated_at >= ? and last_section_id is not null "
                     "order by updated_at desc limit 1", (since,)).fetchone()
    current = row[0] if row else None
    todo = frozenset(r[0] for r in db.execute(
        "select distinct section_id from task where status in ('todo', 'doing') and section_id is not null"))
    recent = frozenset(r[0] for r in db.execute(
        "select distinct section_id from reading where ts_to >= ? and section_id is not null", (since,)))
    return ProgressState(current=current, picked=picked, todo_task_sections=todo, recent=recent - {current})
