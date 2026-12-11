"""Homework tasks linked to the chapters they practise (owner, 2026-12-11).

Each task's own text - from its heading to the next task's heading - is searched in the chapters of the same
subject's other materials (scripts, books; not homework): a section scores by its best chunk, and the nearest
sections with their cosines are stored as the task's links. No model beyond the library's embedder, no waiting
for markup: it works as soon as the course and the sheet are in.
"""
from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from most.library.homework import BBox, HomeworkPage

MAX_WORDS = 180  # a query, not a document: the embedder's query window


def task_texts(pages: Sequence[HomeworkPage], tasks: Sequence[tuple[int, BBox | None]]) -> list[str]:
    """The text of each task (page, heading box): its lines from its heading down to the next task's heading,
    over page breaks. A task without a box starts at the top of its page."""
    starts = [(page, box[1] if box else -1.0) for page, box in tasks]
    order = sorted(range(len(tasks)), key=lambda i: starts[i])
    texts = [""] * len(tasks)
    for rank, i in enumerate(order):
        end = starts[order[rank + 1]] if rank + 1 < len(order) else (float("inf"), 0.0)
        words = [w for p in pages for ln in p.lines
                 if starts[i] <= (p.page, (ln.bbox[1] if ln.bbox else 0.0) + 0.5) < end for w in ln.text.split()]
        texts[i] = " ".join(words[:MAX_WORDS])
    return texts


def nearest_sections(q: np.ndarray, chunk_embs: np.ndarray, chunk_section: np.ndarray, allowed: np.ndarray,
                     k: int = 3) -> list[list[tuple[int, float]]]:
    """For each query vector: the k allowed sections (index, cosine of their best chunk), best first."""
    out: list[list[tuple[int, float]]] = []
    n = len(allowed)
    keep = allowed[chunk_section] if len(chunk_section) else np.zeros(0, bool)
    for v in np.atleast_2d(q):
        best = np.full(n, -np.inf)
        if keep.any():
            np.maximum.at(best, chunk_section[keep], chunk_embs[keep] @ v)
        top = [int(s) for s in np.argsort(-best)[:k] if np.isfinite(best[s])]
        out.append([(s, float(best[s])) for s in top])
    return out


def link_homework(db, snap, embedder, material: int, k: int = 3) -> int:
    """Link every task of a homework material to the nearest sections of its subject's other, non-homework
    materials (open sections only: no overview, nothing marked done). Returns how many tasks got links."""
    import json

    import pymupdf

    from most.library.homework import read_homework_pages

    row = db.execute("select path, subject_id from material where id=?", (material,)).fetchone()
    tasks = db.execute("select id, page, bbox from task where material_id=? order by page, id", (material,)).fetchall()
    course = {r[0] for r in db.execute("select id from material where subject_id=? and id<>? and homework=0",
                                       (row[1], material))}
    with db:
        db.execute("delete from task_link where task_id in (select id from task where material_id=?)", (material,))
    if not tasks or not course or not snap.n:
        return 0
    with pymupdf.open(row[0]) as doc:
        pages = read_homework_pages(doc)
    texts = task_texts(pages, [(t[1], tuple(json.loads(t[2])) if t[2] else None) for t in tasks])
    allowed = np.isin(np.asarray(snap.material_ids), list(course)) & ~np.asarray(snap.closed, bool)
    live = [i for i, t in enumerate(texts) if t.strip()]
    if not live or not allowed.any():
        return 0
    q = np.asarray(embedder.embed_queries([texts[i] for i in live]), dtype=np.float32)
    found = nearest_sections(q, snap.chunk_embs, snap.chunk_section_idx, allowed, k)
    with db:
        for i, links in zip(live, found):
            for rank, (s, score) in enumerate(links, start=1):
                db.execute("insert into task_link(task_id, section_id, rank, score) values (?,?,?,?)",
                           (tasks[i][0], int(snap.section_ids[s]), rank, score))
    return sum(1 for links in found if links)
