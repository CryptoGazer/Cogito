"""Library export and import (owner, 2026-12-10; docs/2-decisions.md, «Экспорт и импорт библиотеки»).

Mark up where a strong model runs (the 4090), carry the library to this laptop or to the demo one.

A bundle is a zip:
  manifest.json            format, version, the books in it, the embedding models whose vectors it carries
  rows.json                the database rows of those books: subject, material, section, chunk, term, edges,
                           topics, skills, subject questions, and the person's state - progress, reading, tasks,
                           closed sections, «I'm here» marks
  files/<n>-<name>         the books themselves
  index/<model>/<name>.npy chunk and summary vectors of those books, and the neutral posts, per embedding model

Import adds the books to the library; a book already there (same file hash) is replaced by the bundle's,
with its state - except the chapters the person closed or opened here: those marks stay (Timur, 2026-12-11:
chapters are closed one by one, only by the person, and a done chapter is never offered). Ids are given anew, so two libraries never clash. Vectors land under their own model; if this
machine runs another embedding model, the books wait for its vectors (`needs_embedding`), markup is kept.
"""
from __future__ import annotations

import io
import json
import re
import sqlite3
import time
import zipfile
from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from most.library.ingest import refresh_library
from most.models.client import Embedder
from most.store.index import LOCK, VectorIndex

FORMAT = "cogito-library"
VERSION = 1
_SAFE = re.compile(r"[^A-Za-z0-9._ -]+")


class BundleError(Exception):
    pass


@dataclass
class ExportReport:
    path: Path
    materials: list[str]
    models: list[str]
    missing_files: list[str] = field(default_factory=list)


@dataclass
class ImportReport:
    added: list[str]
    replaced: list[str]
    models: list[str]
    needs_embedding: bool


# ---------------------------------------------------------------- export

def _ids(rows) -> list[int]:
    return [int(r[0]) for r in rows]


def _rows(db: sqlite3.Connection, table: str, where: str, ids: Collection[int]) -> list[dict]:
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    return [dict(r) for r in db.execute(f"select * from {table} where {where.format(ids=marks)}",
                                        [*ids] * where.count("{ids}"))]


def _npy(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    np.save(buf, arr, allow_pickle=False)
    return buf.getvalue()


def _index_dirs(root: Path) -> list[Path]:
    base = Path(root) / "index"
    return sorted(d for d in base.iterdir() if d.is_dir()) if base.exists() else []


def export_library(db: sqlite3.Connection, root: Path, out: Path,
                   material_ids: Collection[int] | None = None) -> ExportReport:
    """Write the chosen books (all if None) with their markup, vectors and state to `out`."""
    with LOCK:
        db.row_factory = sqlite3.Row
        mats = _ids(db.execute("select id from material order by id")) if material_ids is None else sorted(material_ids)
        m_rows = _rows(db, "material", "id in ({ids})", mats)
        if len(m_rows) != len(mats):
            raise BundleError(f"no such material: {sorted(set(mats) - {m['id'] for m in m_rows})}")
        subjects = sorted({m["subject_id"] for m in m_rows})
        sections = _ids(_rows_raw(db, "select id from section where material_id in ({ids})", mats))
        chunks = _ids(_rows_raw(db, "select id from chunk where section_id in ({ids})", sections))
        sec_set = set(sections)
        rows = {
            "subject": _rows(db, "subject", "id in ({ids})", subjects),
            "subject_question": _rows(db, "subject_question", "subject_id in ({ids})", subjects),
            "material": m_rows,
            "section": _rows(db, "section", "material_id in ({ids})", mats),
            "chunk": _rows(db, "chunk", "section_id in ({ids})", sections),
            "term": _rows(db, "term", "section_id in ({ids})", sections),
            "edge_sim": [e for e in _rows(db, "edge_sim", "a in ({ids})", sections) if e["b"] in sec_set],
            "section_topic": _rows(db, "section_topic", "section_id in ({ids})", sections),
            "section_skill": _rows(db, "section_skill", "section_id in ({ids})", sections),
            "task": _rows(db, "task", "material_id in ({ids})", mats),
            "progress": _rows(db, "progress", "material_id in ({ids})", mats),
            "reading": _rows(db, "reading", "material_id in ({ids})", mats),
        }
        skills = sorted({r["skill_id"] for r in rows["section_skill"]})
        rows["skill"] = _rows(db, "skill", "id in ({ids})", skills)
        active = db.execute("select value from setting where key = 'active'").fetchone()
        rows["active"] = [i for i in (json.loads(active[0]) if active else []) if i in sec_set]

        names = {s["id"]: s["name"] for s in rows["subject"]}
        manifest_books, missing = [], []
        out = Path(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.name + ".part")
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as z:
            for m in m_rows:
                src = Path(m["path"]) if m["path"] else None
                name = f"files/{m['id']}-{_SAFE.sub('_', src.name if src else m['title'])}"
                if src and src.is_file():
                    z.write(src, name)
                else:
                    name = None
                    missing.append(m["title"])
                manifest_books.append({"id": m["id"], "title": m["title"], "subject": names[m["subject_id"]],
                                       "kind": m["kind"], "file_hash": m["file_hash"], "file": name})
            models = []
            chunk_set = set(chunks)
            for d in _index_dirs(root):
                idx = VectorIndex(root, d.name)
                if not idx.exists("chunk_ids"):
                    continue
                group = idx.load_aligned("chunk_ids", "chunks", "chunk_digests")
                if not group or "chunks" not in group:
                    continue  # cut short by a stopped write (docs/bugs.md #44): the target embeds these chunks again
                ids = group["chunk_ids"]
                keep = np.isin(ids, list(chunk_set))
                z.writestr(f"index/{d.name}/chunk_ids.npy", _npy(ids[keep]))
                z.writestr(f"index/{d.name}/chunks.npy", _npy(group["chunks"][keep]))
                if "chunk_digests" in group:  # which text each vector was embedded from (#45)
                    z.writestr(f"index/{d.name}/chunk_digests.npy", _npy(group["chunk_digests"][keep]))
                if idx.exists("summary_ids"):
                    sids = idx.load("summary_ids")
                    skeep = np.isin(sids, list(sec_set))
                    for n in ("summary_ids", "summaries", "summary_digests"):
                        z.writestr(f"index/{d.name}/{n}.npy", _npy(idx.load(n)[skeep]))
                if idx.exists("neutral"):
                    z.writestr(f"index/{d.name}/neutral.npy", _npy(idx.load("neutral")))
                models.append(d.name)
            z.writestr("rows.json", json.dumps(rows, ensure_ascii=False))
            z.writestr("manifest.json", json.dumps({
                "format": FORMAT, "version": VERSION, "created": time.time(),
                "schema": db.execute("pragma user_version").fetchone()[0],
                "materials": manifest_books, "models": models}, ensure_ascii=False, indent=1))
        tmp.replace(out)
        return ExportReport(out, [m["title"] for m in m_rows], models, missing)


def _rows_raw(db: sqlite3.Connection, sql: str, ids: Collection[int]):
    if not ids:
        return []
    return db.execute(sql.format(ids=",".join("?" * len(ids))), list(ids)).fetchall()


# ---------------------------------------------------------------- import

def _columns(db: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in db.execute(f"pragma table_info({table})")]


def _insert(db: sqlite3.Connection, table: str, row: dict, cols: list[str], **override) -> int:
    """Insert a bundle row with this database's columns: a new id, the given ids remapped."""
    data = {k: v for k, v in row.items() if k in cols and k != "id"} | override
    keys = list(data)
    cur = db.execute(f"insert into {table}({','.join(keys)}) values ({','.join('?' * len(keys))})",
                     [data[k] for k in keys])
    return int(cur.lastrowid)


def _read(z: zipfile.ZipFile) -> tuple[dict, dict]:
    try:
        manifest = json.loads(z.read("manifest.json"))
        rows = json.loads(z.read("rows.json"))
    except (KeyError, ValueError) as e:
        raise BundleError(f"not a Cogito library: {e}") from e
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise BundleError("not a Cogito library (no cogito-library manifest)")
    if int(manifest.get("version", 0)) > VERSION:
        raise BundleError(f"library format {manifest.get('version')} is newer than this Cogito ({VERSION}): update")
    return manifest, rows


def import_library(db: sqlite3.Connection, root: Path, bundle: Path, embedder: Embedder,
                   index: VectorIndex) -> ImportReport:
    """Add the bundle's books to this library (the same book is replaced), then rebuild the library."""
    with LOCK:  # the index is rewritten: no rebuild, export or snapshot load in between
        return _import(db, root, bundle, embedder, index)


def _import(db: sqlite3.Connection, root: Path, bundle: Path, embedder: Embedder,
            index: VectorIndex) -> ImportReport:
    try:
        z = zipfile.ZipFile(bundle)
    except (zipfile.BadZipFile, OSError) as e:
        raise BundleError(f"cannot open {Path(bundle).name}: {e}") from e
    with z:
        manifest, rows = _read(z)
        root = Path(root)
        store = root / "materials"
        store.mkdir(parents=True, exist_ok=True)
        files = {b["id"]: b.get("file") for b in manifest.get("materials", [])}
        # everything the bundle holds is read and checked before the database changes (docs/bugs.md #41)
        names = set(z.namelist())
        missing = [f for f in files.values() if f and f not in names]
        if missing:
            raise BundleError(f"the bundle lacks files it lists: {missing[:3]}")
        vectors = {m: _vectors_of(z, m) for m in manifest.get("models", [])}
        known_chunks = {c["id"] for c in rows["chunk"]}
        known_secs = {r["id"] for r in rows["section"]}
        for m, v in vectors.items():
            if not {int(i) for i in v.get("chunk_ids", [])} <= known_chunks or \
                    not {int(i) for i in v.get("summary_ids", [])} <= known_secs:
                raise BundleError(f"vectors of {m} point at rows the bundle does not have")

        # the same book already here: it goes, with its sections, chunks and state
        hashes = {m["file_hash"] for m in rows["material"] if m.get("file_hash")}
        old = [r for r in db.execute("select id, title, file_hash, path from material") if r[2] in hashes]
        # a readable copy of the same book here stays the one the reader opens when the bundle has no file (#48)
        local_copy = {r[2]: Path(r[3]) for r in old if r[3] and Path(r[3]).is_file()}
        old_ids = [int(r[0]) for r in old]
        old_sections = set(_ids(_rows_raw(db, "select id from section where material_id in ({ids})", old_ids)))
        old_chunks = set(_ids(_rows_raw(db, "select id from chunk where section_id in ({ids})", sorted(old_sections))))
        # The person's chapter marks here outlive the replacement: a book marked up again on the 4090 comes with
        # every chapter open, and must not reopen what was closed on this machine (same book, same place, same title).
        marks = {(r[0], r[1], r[2]): r[3] for r in db.execute(
            "select m.file_hash, s.ord, s.title, s.status from section s join material m on m.id = s.material_id "
            f"where m.id in ({','.join('?' * len(old_ids))})", old_ids)} if old_ids else {}
        replaced_hashes = {r[2] for r in old}

        cols = {t: _columns(db, t) for t in ("subject", "subject_question", "material", "section", "chunk", "term",
                                             "edge_sim", "section_topic", "skill", "section_skill", "task",
                                             "progress", "reading")}
        sec_map: dict[int, int] = {}
        chunk_map: dict[int, int] = {}
        added, replaced = [], []
        # The database and the vectors change together or not at all (docs/bugs.md #46): the commit waits for the
        # vector files, and a failure anywhere restores the vector files and drops the book files written for it.
        backup = _index_backup(root)
        written: list[Path] = []
        try:
            for mid in old_ids:
                db.execute("delete from material where id = ?", (mid,))

            subj_map = {}
            for s in rows["subject"]:
                here = db.execute("select id from subject where name = ?", (s["name"],)).fetchone()
                if here:
                    subj_map[s["id"]] = int(here[0])
                    # an empty plan or vibe in the bundle does not erase this machine's (docs/bugs.md #41)
                    db.execute("update subject set plan_text = coalesce(nullif(?, ''), plan_text), "
                               "vibe = coalesce(nullif(?, ''), vibe), lang = coalesce(nullif(?, ''), lang) where id = ?",
                               (s.get("plan_text") or "", s.get("vibe") or "", s.get("lang") or "", here[0]))
                    if s.get("vibe_text"):  # how the subject is studied (library/vibe.py), with who wrote it
                        db.execute("update subject set vibe_text = ?, vibe_source = ? where id = ?",
                                   (s["vibe_text"], s.get("vibe_source") or "model", here[0]))
                else:
                    subj_map[s["id"]] = _insert(db, "subject", s, cols["subject"])
            for q in rows["subject_question"]:
                db.execute("insert into subject_question(subject_id, question, answer, status) values (?, ?, ?, ?) "
                           "on conflict(subject_id, question) do update set answer = excluded.answer, "
                           "status = excluded.status",
                           (subj_map[q["subject_id"]], q["question"], q.get("answer"), q.get("status", "open")))

            mat_map = {}
            for m in rows["material"]:
                name = files.get(m["id"])
                path = _material_path(store, m, name)
                if not name:  # metadata only: keep this machine's readable copy; a path from the bundle is never
                    path = local_copy.get(m.get("file_hash"), path)  # trusted (it could name any file on the disk)
                if name:
                    if not path.exists():
                        written.append(path)
                    path.write_bytes(z.read(name))
                mat_map[m["id"]] = _insert(db, "material", m, cols["material"], subject_id=subj_map[m["subject_id"]],
                                           path=str(path))
                (replaced if m.get("file_hash") in replaced_hashes else added).append(m["title"])

            parents = []
            for s in sorted(rows["section"], key=lambda r: r["id"]):
                sec_map[s["id"]] = _insert(db, "section", s, cols["section"], material_id=mat_map[s["material_id"]],
                                           parent_id=None)
                if s.get("parent_id") is not None:
                    parents.append((s["id"], s["parent_id"]))
            for sid, pid in parents:
                db.execute("update section set parent_id = ? where id = ?", (sec_map.get(pid), sec_map[sid]))
            book_hash = {m["id"]: m.get("file_hash") for m in rows["material"]}
            for s in rows["section"]:
                mark = marks.get((book_hash[s["material_id"]], s["ord"], s["title"]))
                if mark is not None:
                    db.execute("update section set status = ? where id = ?", (mark, sec_map[s["id"]]))
            for c in sorted(rows["chunk"], key=lambda r: r["id"]):
                chunk_map[c["id"]] = _insert(db, "chunk", c, cols["chunk"], section_id=sec_map[c["section_id"]])
            for t in rows["term"]:
                _insert(db, "term", t, cols["term"], section_id=sec_map[t["section_id"]])
            for e in rows["edge_sim"]:
                db.execute("insert or replace into edge_sim(a, b, kind, weight) values (?, ?, ?, ?)",
                           (sec_map[e["a"]], sec_map[e["b"]], e["kind"], e["weight"]))
            for t in rows["section_topic"]:
                db.execute("insert or ignore into section_topic(section_id, topic) values (?, ?)",
                           (sec_map[t["section_id"]], t["topic"]))
            skill_map = {}
            for k in rows["skill"]:
                db.execute("insert or ignore into skill(name) values (?)", (k["name"],))
                skill_map[k["id"]] = int(db.execute("select id from skill where name = ?", (k["name"],)).fetchone()[0])
            for k in rows["section_skill"]:
                db.execute("insert or replace into section_skill(section_id, skill_id, q) values (?, ?, ?)",
                           (sec_map[k["section_id"]], skill_map[k["skill_id"]], k.get("q")))
            remap = lambda sid: sec_map.get(sid) if sid is not None else None  # noqa: E731
            for t in rows["task"]:
                _insert(db, "task", t, cols["task"], material_id=mat_map[t["material_id"]],
                        section_id=remap(t.get("section_id")))
            for p in rows["progress"]:
                db.execute("insert or replace into progress(material_id, last_page, last_section_id, updated_at) "
                           "values (?, ?, ?, ?)", (mat_map[p["material_id"]], p.get("last_page"),
                                                    remap(p.get("last_section_id")), p.get("updated_at")))
            for r in rows["reading"]:
                _insert(db, "reading", r, cols["reading"], material_id=mat_map[r["material_id"]],
                        section_id=remap(r.get("section_id")))

            here = db.execute("select value from setting where key = 'active'").fetchone()
            active = [i for i in (json.loads(here[0]) if here else []) if i not in old_sections]
            active += [sec_map[i] for i in rows.get("active", []) if i in sec_map]
            if here or active:
                db.execute("insert into setting(key, value) values ('active', ?) "
                           "on conflict(key) do update set value = excluded.value", (json.dumps(sorted(set(active))),))

            # vectors: drop the replaced book's rows everywhere, add the bundle's under their own model
            models = list(manifest.get("models", []))
            for d in _index_dirs(root):
                _drop(VectorIndex(root, d.name), old_chunks, old_sections)
            for name in models:
                _append(VectorIndex(root, name), vectors[name], chunk_map, sec_map)
            db.commit()
        except Exception:
            db.rollback()
            _index_restore(root, backup)
            for path in written:
                path.unlink(missing_ok=True)
            raise

    ok = refresh_library(db, embedder, index)
    have = set(index.load("chunk_ids").tolist()) if index.exists("chunk_ids") else set()
    needs = not ok or any(int(r[0]) not in have for r in db.execute("select id from chunk"))
    return ImportReport(added, replaced, models, needs)


def _index_backup(root: Path) -> dict[Path, dict[str, bytes]]:
    """The bytes of every vector file, per model folder: an import that fails puts them back."""
    return {d: {p.name: p.read_bytes() for p in d.glob("*.npy")} for d in _index_dirs(root)}


def _index_restore(root: Path, backup: dict[Path, dict[str, bytes]]) -> None:
    for d in _index_dirs(root):
        saved = backup.get(d, {})
        for p in d.glob("*.npy"):
            if p.name not in saved:
                p.unlink()
        for name, data in saved.items():
            (d / name).write_bytes(data)
        if not saved and not any(d.iterdir()):
            d.rmdir()


def _material_path(store: Path, m: dict, name: str | None) -> Path:
    """Where a bundle's book is written: a plain file name built from safe characters only, inside materials/
    (a crafted file_hash or name like «../../x» must not leave the folder; docs/bugs.md #40)."""
    stem = _SAFE.sub("_", str(m.get("file_hash") or m["id"]))[:16].strip("._ ") or str(m["id"])
    base = Path(name).name.split("-", 1)[-1] if name else str(m.get("title") or m["id"])
    base = _SAFE.sub("_", base).strip("._ ") or "material"
    path = (store / f"{stem}-{base}").resolve()
    if not path.is_relative_to(store.resolve()):
        raise BundleError(f"material path leaves the library folder: {path}")
    return path


def _drop(idx: VectorIndex, chunks: set[int], sections: set[int]) -> None:
    if chunks and idx.exists("chunk_ids"):
        group = idx.load_aligned("chunk_ids", "chunks", "chunk_digests")
        if group is None:  # cut short by a stopped write (#44): nothing can be matched, the next refresh rebuilds it
            return
        ids = group["chunk_ids"]
        keep = ~np.isin(ids, list(chunks))
        if not keep.all():
            idx.save("chunks", group["chunks"][keep])
            if "chunk_digests" in group:
                idx.save("chunk_digests", group["chunk_digests"][keep])
            idx.save("chunk_ids", ids[keep])
    if sections and idx.exists("summary_ids"):
        ids = idx.load("summary_ids")
        keep = ~np.isin(ids, list(sections))
        if not keep.all():
            for n in ("summaries", "summary_digests"):
                idx.save(n, idx.load(n)[keep])
            idx.save("summary_ids", ids[keep])


def _vectors_of(z: zipfile.ZipFile, model: str) -> dict[str, np.ndarray]:
    """One model's arrays from the bundle, checked: numbers, not objects; one row per id."""
    out = {}
    for n in ("chunk_ids", "chunks", "chunk_digests", "summary_ids", "summaries", "summary_digests", "neutral"):
        try:
            data = z.read(f"index/{model}/{n}.npy")
        except KeyError:
            continue
        try:
            out[n] = np.load(io.BytesIO(data), allow_pickle=False)
        except (ValueError, OSError, EOFError) as e:
            raise BundleError(f"broken vectors in the bundle: index/{model}/{n}.npy: {e}") from e
    for ids, vecs in (("chunk_ids", "chunks"), ("summary_ids", "summaries")):
        if (ids in out) != (vecs in out) or (ids in out and len(out[ids]) != len(out[vecs])):
            raise BundleError(f"vectors of {model}: {ids} and {vecs} do not match")
    if "chunk_digests" in out and len(out["chunk_digests"]) != len(out.get("chunk_ids", [])):
        raise BundleError(f"vectors of {model}: chunk_ids and chunk_digests do not match")
    return out


def _append(idx: VectorIndex, v: dict[str, np.ndarray], chunk_map: dict[int, int], sec_map: dict[int, int]) -> None:
    ids, vecs = v.get("chunk_ids"), v.get("chunks")
    if ids is not None and vecs is not None and len(ids):
        new = np.asarray([chunk_map[int(i)] for i in ids], dtype=np.int64)
        # a bundle from before digests: "" means unknown, and the vector is trusted as the old code did (#45)
        digs = v.get("chunk_digests", np.asarray([""] * len(ids), dtype="<U16"))
        here = idx.load_aligned("chunk_ids", "chunks", "chunk_digests")
        if here:  # an intact group here: append to it; one cut short by a stopped write is replaced (#44)
            old_digs = here.get("chunk_digests", np.asarray([""] * len(here["chunk_ids"]), dtype="<U16"))
            new = np.concatenate([here["chunk_ids"], new])
            vecs = np.concatenate([here["chunks"], vecs])
            digs = np.concatenate([old_digs, digs])
        idx.save("chunks", vecs.astype(np.float32))
        idx.save("chunk_digests", np.asarray(digs, dtype="<U16"))
        idx.save("chunk_ids", new)
    sids = v.get("summary_ids")
    if sids is not None and len(sids):
        svecs, digests = v["summaries"], v.get("summary_digests", np.asarray([""] * len(sids), dtype="<U16"))
        new = np.asarray([sec_map[int(i)] for i in sids], dtype=np.int64)
        if idx.exists("summary_ids"):
            new = np.concatenate([idx.load("summary_ids"), new])
            svecs = np.concatenate([idx.load("summaries"), svecs])
            digests = np.concatenate([idx.load("summary_digests"), digests])
        idx.save("summaries", svecs.astype(np.float32))
        idx.save("summary_ids", new)
        idx.save("summary_digests", digests.astype("<U16"))
    neutral = v.get("neutral")
    if neutral is not None and not idx.exists("neutral"):
        idx.save("neutral", neutral)
