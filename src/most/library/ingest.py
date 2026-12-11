"""Library ingest, steps 1–5 (docs/3-architecture.md, section 3).

After `ready` the library already works: search by chunks, title dictionary, basic graph,
background. Markup by the thinking model comes later, in the background (M3).

Each step is idempotent and resumable: material.status records the last finished step.
The vector index maps rows to chunk ids per embedding model (index/<model>/chunk_ids.npy),
so switching the model simply embeds whatever is missing for it.
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np
import pymupdf

from most.library.background import neutral_matrix, section_background
from most.library.book_terms import save_book_terms
from most.library.chunk import ChunkDraft, chunk_section
from most.library.graph import sim_edges
from most.library.layout import Layout, last_page, lines_within, page_texts, read_layout, section_bounds
from most.library.markup_store import clear_section
from most.library.pdf import NO_TEXT_LAYER, check_text_layer, document_title, extract_sections, is_service_title
from most.library.terms import Dictionary, title_terms
from most.library.textfiles import split_file, text_kind
from most.library.vibe import embed_vibes
from most.models.client import Embedder, ModelError
from most.store.index import LOCK, VectorIndex

Progress = Callable[[str, int, int], None]
ORDER = ["loaded", "structured", "chunked", "ready"]
SIGMA_FLOOR = 0.02
PATH_SEP = " › "
# The title a chunk or summary is embedded with: the section's parents first, "Grundlagen › Rechensysteme › Definition".
FULL_TITLE = "case when s.path != '' then s.path || ' › ' || s.title else s.title end"


class IngestError(Exception):
    pass


def _hash(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _subject_id(db: sqlite3.Connection, name: str) -> int:
    row = db.execute("select id from subject where name = ?", (name,)).fetchone()
    if row:
        return row[0]
    return db.execute("insert into subject(name) values (?)", (name,)).lastrowid


def _status(db, mid) -> str:
    return db.execute("select status from material where id = ?", (mid,)).fetchone()[0]


def _set_status(db, mid, status):
    db.execute("update material set status = ?, error = null where id = ?", (status, mid))
    db.commit()


def ingest_pdf(path: Path, subject: str, db: sqlite3.Connection, embedder: Embedder,
               index: VectorIndex, on_progress: Progress | None = None, rebuild: bool = True,
               name: str | None = None, digest: str | None = None) -> int:
    """`digest`: the file's SHA-256 when the caller has it already (the hub hashes an upload while copying it)."""
    path = Path(path)
    report = on_progress or (lambda step, done, total: None)
    digest = digest or _hash(path)
    sid = _subject_id(db, subject)
    row = db.execute("select id from material where subject_id = ? and file_hash = ?", (sid, digest)).fetchone()

    with pymupdf.open(path) as doc:
        if row is None:
            ok, _ = check_text_layer(doc)
            if not ok:
                db.rollback()
                raise IngestError(NO_TEXT_LAYER)
            title = document_title(doc, Path(name or path.name).stem)
            mid = db.execute("insert into material(subject_id, kind, path, title, file_hash) values (?, 'pdf', ?, ?, ?)",
                             (sid, str(path.resolve()), title, digest)).lastrowid
            db.commit()
        else:
            mid = row[0]

        if _status(db, mid) == "loaded":
            report("structure", 0, 1)
            db.execute("delete from section where material_id = ?", (mid,))
            for i, s in enumerate(extract_sections(doc)):
                db.execute("insert into section(material_id, title, level, page_from, page_to, ord, source, path) "
                           "values (?, ?, ?, ?, ?, ?, ?, ?)",
                           (mid, s.title, s.level, s.page_from, s.page_to, i, s.source, PATH_SEP.join(s.path)))
            _set_status(db, mid, "structured")
            report("structure", 1, 1)

        if _status(db, mid) == "structured":
            report("chunk", 0, 1)
            layout = read_layout(doc)  # read once: chunks and book terms share its section bounds
            cuts = _cut_pdf(db, mid, layout)
            db.execute("delete from chunk where section_id in (select id from section where material_id = ?)", (mid,))
            for k, cut in enumerate(cuts):
                report("chunk", k, len(cuts))
                db.execute("update section set page_to = ? where id = ?", (cut.page_to, cut.section_id))
                if not is_service(cut.kind, cut.title):  # Index, Contents, Chapter Review...: never matched
                    _insert_chunks(db, cut.section_id, cut.drafts)
            report("terms", 0, 1)
            save_book_terms(db, mid, doc, layout)  # bold terms and Key Terms: seconds, no model
            report("terms", 1, 1)
            _set_status(db, mid, "chunked")
            report("chunk", len(cuts), len(cuts))

    return _finish(db, mid, embedder, index, report, rebuild)


@dataclass(frozen=True)
class Cut:
    """One section cut by the current rules: its chunks and the last page its text reaches."""
    section_id: int
    title: str
    kind: str | None
    drafts: list[ChunkDraft]
    page_to: int


TINY_WORDS = 8      # fewer words than this besides the title: a heading with a stray note, nothing to find
REPEAT_SHARE = 0.85  # this share of a section's words already in an earlier one: a repeated agenda slide
COVER_WORDS = 60     # a first slide this short, before any heading of the deck: the title slide
_WORD = re.compile(r"\w+")


def _body_words(title: str, drafts: list[ChunkDraft]) -> list[str]:
    head = set(_WORD.findall(title.lower()))
    return [w for w in _WORD.findall(" ".join(c.text for c in drafts).lower()) if w not in head and not w.isdigit()]


def _cut_pdf(db: sqlite3.Connection, material_id: int, layout: Layout,
             kinds: dict[int, str | None] | None = None) -> list[Cut]:
    """Every section of a PDF material, cut at its heading (layout.py) — at ingest, when a section comes back
    from service and in rechunk_material alike. Service sections are cut too; callers skip their chunks.

    Without the user's choice (kind null) a section with almost no text or under a service chapter (the
    preface) gets no chunks, and in a slide deck neither does a repeat of an earlier slide (the agenda shown
    between parts) nor the title slide: they would only answer queries with noise. They stay in the reader;
    the user brings one back with kind 'content'.
    `kinds` overrides section.kind before it is saved (set_section_kind)."""
    secs = db.execute("select id, title, page_from, kind, path from section where material_id = ? order by ord, id",
                      (material_id,)).fetchall()
    kinds = kinds or {}
    bounds = section_bounds(layout, [(row[1], row[2]) for row in secs])
    cuts, seen = [], []
    for k, ((sid, title, first, kind, path), lines) in enumerate(zip(secs, lines_within(layout, bounds))):
        kind = kinds.get(sid, kind)
        drafts = chunk_section(page_texts(lines))
        words = _body_words(title, drafts)
        bag = set(words)
        if kind is None and drafts:
            repeat = layout.slides and len(bag) >= TINY_WORDS and any(
                len(bag & e) >= REPEAT_SHARE * len(bag) for e in seen)
            cover = layout.slides and k == 0 and first == 1 and len(words) < COVER_WORDS
            under_service = bool(path) and is_service_title(path.split(PATH_SEP)[0])  # Preface › About OpenStax
            if len(words) < TINY_WORDS or repeat or cover or under_service:
                drafts = []
        seen.append(bag)
        cuts.append(Cut(sid, title, kind, drafts, last_page(lines, first)))
    return cuts


def _line_pages(lines: list[str], first: int, last: int) -> list[tuple[int, str]]:
    """A text material's "pages" are its lines."""
    return [(n, lines[n - 1]) for n in range(first, min(last, len(lines)) + 1)]


def _cut_text(db: sqlite3.Connection, material_id: int, text: str,
              kinds: dict[int, str | None] | None = None) -> list[Cut]:
    lines, kinds = text.splitlines(), kinds or {}
    return [Cut(sid, title, kinds.get(sid, kind), chunk_section(_line_pages(lines, a, b)), b)
            for sid, title, a, b, kind in db.execute(
                "select id, title, page_from, page_to, kind from section where material_id = ? order by ord, id",
                (material_id,))]


def _decode(data: bytes) -> str:
    return data.decode("utf-8-sig", errors="replace")  # a byte order mark is not text (#42)


def _read_text(path: Path) -> str:
    return _decode(Path(path).read_bytes())


def _insert_chunks(db: sqlite3.Connection, section_id: int, drafts: list[ChunkDraft]) -> None:
    db.executemany("insert into chunk(section_id, page, text, tokens) values (?, ?, ?, ?)",
                   [(section_id, c.page, c.text, c.tokens) for c in drafts])


def rechunk_material(db: sqlite3.Connection, material_id: int) -> int:
    """Cut a material's chunks again by the current rules: libraries ingested before P9 were cut at page
    breaks, so most sections began with the end of the previous one. Only a section whose chunk texts
    change gets new chunks (and new vectors on the next refresh_library); the rest keep theirs, so a
    second run changes nothing. Page bounds and book terms follow. Returns the number of sections re-cut;
    the caller refreshes the library afterwards.

    Section paths (the titles above a leaf) are filled in too; a section whose path changes gets new chunks,
    so its vectors are made again with the new title."""
    path, kind, name = db.execute("select path, kind, title from material where id = ?", (material_id,)).fetchone()
    if not Path(path).exists():
        raise FileNotFoundError(path)
    if kind != "pdf":
        text = _read_text(path)
        moved = _fill_paths(db, material_id, [(p.title, p.path) for p in split_file(text, Path(path).suffix, name)])
        return _apply_cuts(db, _cut_text(db, material_id, text), moved)
    with pymupdf.open(path) as doc:
        moved = _fill_paths(db, material_id, [(s.title, s.path) for s in extract_sections(doc)])
        layout = read_layout(doc)
        changed = _apply_cuts(db, _cut_pdf(db, material_id, layout), moved)
        save_book_terms(db, material_id, doc, layout)  # commits
    return changed


def _fill_paths(db: sqlite3.Connection, material_id: int, parts: list[tuple[str, tuple[str, ...]]]) -> set[int]:
    """Paths by the current rules, matched to the stored sections in order and by title (sections added
    since, such as back matter, are passed over). Returns the sections whose path changed."""
    moved, k = set(), 0
    for sid, title, old in db.execute("select id, title, path from section where material_id = ? order by ord, id",
                                      (material_id,)).fetchall():
        j = next((j for j in range(k, len(parts)) if parts[j][0] == title), None)
        if j is None:
            continue
        k = j + 1
        new = PATH_SEP.join(parts[j][1])
        if new != old:
            db.execute("update section set path = ? where id = ?", (new, sid))
            moved.add(sid)
    return moved


def _apply_cuts(db: sqlite3.Connection, cuts: list[Cut], force: set[int] = frozenset()) -> int:
    changed = 0
    for cut in cuts:
        want = [] if is_service(cut.kind, cut.title) else cut.drafts
        have = [tuple(r) for r in db.execute("select page, text from chunk where section_id = ? order by id",
                                             (cut.section_id,))]
        if have != [(c.page, c.text) for c in want] or (cut.section_id in force and (have or want)):
            db.execute("delete from chunk where section_id = ?", (cut.section_id,))
            _insert_chunks(db, cut.section_id, want)
            if not want:  # nothing left to find here: the model's summary would still match hooks
                clear_section(db, cut.section_id)
            changed += 1
        db.execute("update section set page_to = ? where id = ?", (cut.page_to, cut.section_id))
    db.commit()
    return changed


def _finish(db, mid, embedder, index, report, rebuild: bool) -> int:
    embed_missing(db, embedder, index, report)
    if rebuild:  # a folder rebuilds the library once, after its last file
        embed_summaries(db, embedder, index, report)
        rebuild_library(db, embedder, index, report)
        _set_status(db, mid, "ready")
        report("ready", 1, 1)
    return mid


NOT_TEXT = "Not a text file."
NO_TEXT = "The file has no text."


def ingest_text(path: Path, subject: str, db: sqlite3.Connection, embedder: Embedder,
                index: VectorIndex, on_progress: Progress | None = None, rebuild: bool = True,
                name: str | None = None, digest: str | None = None) -> int:
    """Markdown, plain text or code (TASKS item 3): the same steps as a PDF, with line numbers as pages.
    `name` is the file's own name when it is stored under another one (hub uploads)."""
    path = Path(path)
    name = name or path.name
    report = on_progress or (lambda step, done, total: None)
    kind = text_kind(path.suffix)
    if kind is None:
        raise IngestError(f"Unsupported file type: {path.suffix or path.name}")
    data = path.read_bytes()  # once: the binary check, the text and the hash
    if b"\x00" in data[:8192]:
        raise IngestError(NOT_TEXT)
    text = _decode(data)
    if not text.strip():
        raise IngestError(NO_TEXT)
    digest = digest or hashlib.sha256(data).hexdigest()
    sid = _subject_id(db, subject)
    row = db.execute("select id from material where subject_id = ? and file_hash = ?", (sid, digest)).fetchone()
    if row is None:
        mid = db.execute("insert into material(subject_id, kind, path, title, file_hash) values (?, ?, ?, ?, ?)",
                         (sid, kind, str(path.resolve()), name, digest)).lastrowid
        db.commit()
    else:
        mid = row[0]
    if _status(db, mid) == "loaded":
        report("structure", 0, 1)
        db.execute("delete from section where material_id = ?", (mid,))
        for i, part in enumerate(split_file(text, path.suffix, name)):
            db.execute("insert into section(material_id, title, level, page_from, page_to, ord, source, path) "
                       "values (?, ?, ?, ?, ?, ?, ?, ?)",
                       (mid, part.title, part.level, part.line_from, part.line_to, i, part.source,
                        PATH_SEP.join(part.path)))
        _set_status(db, mid, "structured")
        report("structure", 1, 1)
    if _status(db, mid) == "structured":
        cuts = _cut_text(db, mid, text)
        db.execute("delete from chunk where section_id in (select id from section where material_id = ?)", (mid,))
        for k, cut in enumerate(cuts):
            report("chunk", k, len(cuts))
            if not is_service(cut.kind, cut.title):
                _insert_chunks(db, cut.section_id, cut.drafts)
        _set_status(db, mid, "chunked")
        report("chunk", len(cuts), len(cuts))
    return _finish(db, mid, embedder, index, report, rebuild)


def ingest_path(path: Path, subject: str, db: sqlite3.Connection, embedder: Embedder,
                index: VectorIndex, on_progress: Progress | None = None, rebuild: bool = True,
                name: str | None = None, digest: str | None = None) -> int:
    """A PDF or a text file, by its extension. `digest`: its SHA-256 when the caller has it (else it is computed)."""
    path = Path(path)
    if path.suffix.lower() == ".pdf":
        return ingest_pdf(path, subject, db, embedder, index, on_progress, rebuild, name, digest)
    return ingest_text(path, subject, db, embedder, index, on_progress, rebuild, name, digest)


SKIP_DIRS = frozenset({"node_modules", "__pycache__", "venv", "dist", "build", "target", "site-packages"})


@dataclass
class FolderReport:
    added: list[Path] = field(default_factory=list)
    skipped: list[tuple[Path, str]] = field(default_factory=list)
    material_ids: list[int] = field(default_factory=list)


def ingest_folder(root: Path, subject: str, db: sqlite3.Connection, embedder: Embedder,
                  index: VectorIndex, on_progress: Progress | None = None) -> FolderReport:
    """A folder of code and homework: one material per supported file, the library rebuilt once at the end.
    Hidden files and folders, dependencies and build output are ignored; other files are reported as skipped."""
    root = Path(root)
    report = on_progress or (lambda step, done, total: None)
    out = FolderReport()
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).parts
        if not path.is_file() or any(p.startswith(".") or p in SKIP_DIRS for p in rel):
            continue
        if path.suffix.lower() != ".pdf" and text_kind(path.suffix) is None:
            out.skipped.append((path, "unsupported type"))
            continue
        try:
            out.material_ids.append(ingest_path(path, subject, db, embedder, index, report, rebuild=False))
            out.added.append(path)
        except IngestError as e:
            out.skipped.append((path, str(e)))
    if out.material_ids:
        embed_summaries(db, embedder, index, report)
        rebuild_library(db, embedder, index, report)
        for mid in out.material_ids:
            _set_status(db, mid, "ready")
        report("ready", 1, 1)
    return out


def is_service(kind: str | None, title: str) -> bool:
    """The user's choice (section.kind) wins; without one the title rule decides."""
    return kind == "service" or (kind is None and is_service_title(title))


SECTION_KINDS = (None, "content", "service")


def set_section_kind(db: sqlite3.Connection, section_id: int, kind: str | None, embedder: Embedder,
                     index: VectorIndex, report: Progress | None = None, refresh: bool = True) -> bool:
    """The user overrides the service rule for one section; None hands it back to the title rule.

    A section that becomes service loses its chunks and the model's markup; one that comes back is
    chunked again from its PDF. The choice is saved even when the embed server is down: then this
    returns False and the next refresh_library embeds the new chunks; refresh=False only saves.
    The caller reloads the snapshot after True.
    """
    if kind not in SECTION_KINDS:
        raise ValueError(f"unknown section kind {kind!r}")
    row = db.execute("select s.title, m.path, m.id, m.kind from section s "
                     "join material m on m.id = s.material_id where s.id = ?", (section_id,)).fetchone()
    if row is None:
        raise LookupError(f"no section {section_id}")
    title, path, material_id, material_kind = row
    has_chunks = db.execute("select 1 from chunk where section_id = ? limit 1", (section_id,)).fetchone()
    back, layout = None, None
    if not is_service(kind, title) and not has_chunks:
        if not Path(path).exists():
            raise FileNotFoundError(path)
        # Before any write: a missing file changes nothing. Cut exactly as at ingest.
        if material_kind == "pdf":
            with pymupdf.open(path) as doc:
                layout = read_layout(doc)
            cuts = _cut_pdf(db, material_id, layout, {section_id: kind})
        else:
            cuts = _cut_text(db, material_id, _read_text(path), {section_id: kind})
        back = next(c for c in cuts if c.section_id == section_id)
    db.execute("update section set kind = ? where id = ?", (kind, section_id))
    if is_service(kind, title):
        db.execute("delete from chunk where section_id = ?", (section_id,))
        db.execute("delete from term where section_id = ? and source = 'book'", (section_id,))
        clear_section(db, section_id)
    elif back is not None:
        _insert_chunks(db, section_id, back.drafts)
        db.execute("update section set page_to = ? where id = ?", (back.page_to, section_id))
        if material_kind == "pdf":
            with pymupdf.open(path) as doc:  # a Key Terms list may hand terms to the section that came back
                save_book_terms(db, material_id, doc, layout)
    db.commit()
    return refresh and refresh_library(db, embedder, index, report)


def _drop_service_chunks(db: sqlite3.Connection) -> None:
    """Libraries ingested before the service-section rule still hold chunks of Index, Contents..."""
    ids = [sid for sid, title, kind in db.execute("select id, title, kind from section") if is_service(kind, title)]
    if ids and db.execute(f"select 1 from chunk where section_id in ({','.join('?' * len(ids))}) limit 1",
                          ids).fetchone():
        db.execute(f"delete from chunk where section_id in ({','.join('?' * len(ids))})", ids)
        db.commit()


def _chunk_rows(db: sqlite3.Connection) -> list[tuple]:
    """(id, text, full title, material title, subject) of every chunk: everything that goes into its vector."""
    return db.execute(f"select c.id, c.text, {FULL_TITLE}, m.title, sj.name from chunk c "
                      "join section s on s.id = c.section_id "
                      "join material m on m.id = s.material_id "
                      "join subject sj on sj.id = m.subject_id order by c.id").fetchall()


def _chunk_digest(row: tuple) -> str:
    return _summary_digest(row[4], row[3], row[2], row[1])


def _chunk_index(index: VectorIndex, digests: dict[int, str]) -> tuple[np.ndarray, np.ndarray, np.ndarray, bool]:
    """The model's chunk vectors that still match their chunk: (ids, vectors, digests, intact), where intact means
    the stored group needed no change (nothing dropped, digests already stored).

    A vector stays only while its chunk exists and its digest (subject, material, full title, text) is the one it was
    embedded from. SQLite hands a deleted chunk's id to the next new chunk, so an id alone does not tell that the
    text changed (docs/bugs.md #45). Ids and vectors of different lengths, a write that stopped between two files
    (#44), cannot be matched any more: the group starts empty. An index from before digests is trusted as it is."""
    group = index.load_aligned("chunk_ids", "chunks", "chunk_digests")
    if not group:
        empty = (np.zeros(0, np.int64), np.zeros((0, index.dimensions or 1), np.float32), np.zeros(0, "<U16"))
        return (*empty, group == {})
    ids, vecs = group["chunk_ids"], group["chunks"]
    have = group.get("chunk_digests")
    have = have if have is not None else np.asarray([digests.get(int(i), "") for i in ids], dtype="<U16")
    keep = np.asarray([int(i) in digests and (d == "" or d == digests[int(i)]) for i, d in zip(ids, have)], bool)
    digs = np.asarray([digests[int(i)] for i in ids[keep]], dtype="<U16")
    intact = "chunk_digests" in group and bool(keep.all()) and bool(np.all(have == digs))
    return ids[keep], vecs[keep], digs, intact


def embed_missing(db: sqlite3.Connection, embedder: Embedder, index: VectorIndex, report: Progress) -> None:
    """Embed every chunk of the library that this model's index does not have yet, or has for an older text."""
    _drop_service_chunks(db)
    rows = _chunk_rows(db)
    digests = {r[0]: _chunk_digest(r) for r in rows}
    ids, vecs, digs, intact = _chunk_index(index, digests)
    known = set(ids.tolist())
    todo = [r for r in rows if r[0] not in known]
    if not todo and intact:
        return
    batch = 64
    new_vecs, new_ids = [], []
    for i in range(0, len(todo), batch):
        report("embed", i, len(todo))
        part = todo[i:i + batch]
        new_vecs.append(embedder.embed_docs([r[1] for r in part], [r[2] for r in part],
                                            subjects=[r[4] for r in part], materials=[r[3] for r in part]))
        new_ids.extend(r[0] for r in part)
    if new_vecs:
        fresh = np.concatenate(new_vecs).astype(np.float32)
        vecs = np.concatenate([vecs, fresh]) if len(vecs) else fresh
        ids = np.concatenate([ids, np.asarray(new_ids, dtype=np.int64)])
        digs = np.concatenate([digs, np.asarray([digests[i] for i in new_ids], dtype="<U16")])
    index.save("chunks", vecs.astype(np.float32))
    index.save("chunk_digests", digs)
    index.save("chunk_ids", ids)
    report("embed", len(todo), len(todo))


def _summary_digest(*parts: str) -> str:
    """Of everything that goes into a summary's vector: a new section path or material title embeds it again."""
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:16]


def embed_summaries(db: sqlite3.Connection, embedder: Embedder, index: VectorIndex, report: Progress) -> None:
    """Embed the summary of every marked-up section (markup = 'done') that this model's index lacks.

    A summary is embedded as a document, in the same format as chunks, and only again when its text
    changes. Vectors of sections that are no longer done or no longer exist are dropped. Idempotent:
    on a 16 GB machine the setup and embed servers take turns, and whatever markup produced while the
    embed server was down is embedded on the next call.
    """
    rows = db.execute(f"select s.id, {FULL_TITLE}, s.summary, m.title, sj.name from section s "
                      "join material m on m.id = s.material_id join subject sj on sj.id = m.subject_id "
                      "where s.markup = 'done' and trim(s.summary) != '' order by s.id").fetchall()
    have = {}
    if index.exists("summary_ids"):
        for sid, digest, vec in zip(index.load("summary_ids"), index.load("summary_digests"),
                                    index.load("summaries")):
            have[int(sid)] = (str(digest), vec)
    digests = {r[0]: _summary_digest(r[4], r[3], r[1], r[2]) for r in rows}
    todo = [r for r in rows if r[0] not in have or have[r[0]][0] != digests[r[0]]]
    if not todo and set(have) == set(digests):
        return
    fresh = {}
    if todo:
        report("embed", 0, len(todo))
        vecs = embedder.embed_docs([r[2] for r in todo], [r[1] for r in todo],
                                   subjects=[r[4] for r in todo], materials=[r[3] for r in todo])
        fresh = {r[0]: np.asarray(v, dtype=np.float32) for r, v in zip(todo, vecs)}
        report("embed", len(todo), len(todo))
    ids = [r[0] for r in rows]
    dim = (embedder.dimensions or next((len(v) for v in fresh.values()), None)
           or next((len(v) for _, v in have.values()), 1))
    matrix = (np.stack([fresh[i] if i in fresh else have[i][1] for i in ids]).astype(np.float32) if ids
              else np.zeros((0, dim), dtype=np.float32))
    index.save("summaries", matrix)
    index.save("summary_ids", np.asarray(ids, dtype=np.int64))
    index.save("summary_digests", np.asarray([digests[i] for i in ids], dtype="<U16"))


def refresh_library(db: sqlite3.Connection, embedder: Embedder, index: VectorIndex,
                    report: Progress | None = None) -> bool:
    """After a markup batch: embed new or changed summaries, then rebuild section vectors, graph,
    background and title terms. Markup edges (prereq, same_method) and model/user terms are kept.

    Returns False and leaves the library exactly as it was when the embed server is unreachable
    (on a 16 GB Mac it is off while the setup model runs); call it again once the server is up.
    The caller reloads the Runtime snapshot after True.
    """
    with LOCK:
        report = report or (lambda step, done, total: None)
        try:
            embed_missing(db, embedder, index, report)  # chunks of a section the user brought back
            embed_summaries(db, embedder, index, report)
            embed_vibes(db, embedder, index)  # how each subject is studied (library/vibe.py)
            rebuild_library(db, embedder, index, report)
        except ModelError:
            db.rollback()
            return False
        return True


def rebuild_library(db: sqlite3.Connection, embedder: Embedder, index: VectorIndex, report: Progress) -> None:
    """Library-wide artefacts: section vectors, background, similarity graph, title dictionary."""
    with LOCK:
        report("library", 0, 1)
        _drop_service_chunks(db)
        sections = db.execute("select id, title, kind from section order by id").fetchall()
        sec_ids = np.asarray([r[0] for r in sections], dtype=np.int64)
        pos = {int(s): i for i, s in enumerate(sec_ids)}
        chunk_sec = dict(db.execute("select id, section_id from chunk").fetchall())
        # rows of deleted materials and of changed texts go; a group cut short by a stopped write starts empty
        chunk_ids, chunks, chunk_digs, _ = _chunk_index(index, {r[0]: _chunk_digest(r) for r in _chunk_rows(db)})
        csec = np.asarray([pos[chunk_sec[int(c)]] for c in chunk_ids], dtype=np.int64)

        # no chunks at all (every section service): keep the model's size, not 1 (docs/bugs.md #42)
        dim = chunks.shape[1] if len(chunks) else (getattr(embedder, "dimensions", None) or 1)
        if not len(chunks):
            chunks = np.zeros((0, dim), dtype=np.float32)
        sec_vecs = np.zeros((len(sec_ids), dim), dtype=np.float32)
        if len(chunks):
            np.add.at(sec_vecs, csec, chunks)
        norms = np.linalg.norm(sec_vecs, axis=1, keepdims=True)
        sec_vecs = sec_vecs / np.where(norms > 0, norms, 1.0)
        # A marked-up section is represented in the graph by its summary; the rest keep the chunk mean.
        # Chunks stay the source of search, best paragraph and page; mu/sigma are not affected.
        if index.exists("summary_ids") and len(chunks):
            done = {r[0] for r in db.execute("select id from section where markup = 'done'")}
            for sid, vec in zip(index.load("summary_ids"), index.load("summaries")):
                if int(sid) in pos and int(sid) in done and vec.shape[0] == dim:
                    sec_vecs[pos[int(sid)]] = vec

        neutral = neutral_matrix(embedder, index)
        mu, sigma = section_background(chunks, csec, neutral, len(sec_ids), SIGMA_FLOOR)

        index.save("chunks", chunks)
        index.save("chunk_digests", chunk_digs)
        index.save("chunk_ids", chunk_ids)
        index.save("section_ids", sec_ids)
        index.save("sections", sec_vecs)
        index.save("bg_mu", mu)
        index.save("bg_sigma", sigma)

        db.execute("delete from edge_sim where kind = 'embed'")
        for a, b, w in sim_edges(sec_vecs):
            db.execute("insert into edge_sim(a, b, kind, weight) values (?, ?, 'embed', ?)", (int(sec_ids[a]), int(sec_ids[b]), w))

        # A title term the user edited (source = 'user', origin = the original text) is not brought back.
        edited = {(r[0], r[1]) for r in db.execute("select section_id, origin from term "
                                                   "where source = 'user' and origin is not null")}
        rows = [(t, sid) for sid, title, kind in sections if not is_service(kind, title) for t in title_terms(title)
                if (sid, t) not in edited]
        d = Dictionary.build(rows, n_sections=len(sections))
        db.execute("delete from term where source = 'title'")
        for term, entries in d.entries.items():
            for sid, w in entries:
                db.execute("insert into term(section_id, term, weight, source, origin) values (?, ?, ?, 'title', ?)",
                           (sid, term, w, term))
        db.commit()
        report("library", 1, 1)
