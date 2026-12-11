"""What to mark up first (approach 1 of the markup speed-up, docs/reviews/2026-12-10-markup-speed-bench.md).

A whole textbook takes the setup model about an hour; the person needs a few sections now. The order,
asked again before every section, so it follows the person while the job runs:

  0. sections the person picked ("I'm here");
  1. the section read now and sections with open tasks;
  2. the rest of their chapters: forward from the anchor first, then back;
  3. prerequisites the model has found for them, and sections read in the last days;
  4. the chapter after the one read now;
  5. the rest of the book, in its order.

A chapter is not always a section of its own (only TOC leaves are sections), so chapters are found
from the run of sections: a new one starts after a review block (Chapter Review, Key Terms...), or
when the leading number of the titles changes ("2.3" -> "3.1"); without either, blocks of five.
"""
from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable

from most.engine.progress import ProgressState

BLOCK = 5
_NUMBER = re.compile(r"^\s*(?:chapter|part|unit|kapitel|teil|глава|часть|раздел)?\s*(\d+)\b", re.IGNORECASE)


def chapters(db: sqlite3.Connection, material_id: int) -> dict[int, int]:
    """section id -> chapter number, for every section of the material."""
    from most.library.ingest import is_service

    rows = db.execute("select id, title, kind from section where material_id = ? order by ord, id",
                      (material_id,)).fetchall()
    out: dict[int, int] = {}
    chapter, after_service, number, breaks = 0, False, None, 0
    for sid, title, kind in rows:
        service = is_service(kind, title)
        m = _NUMBER.match(title)
        n = int(m.group(1)) if m else None
        if not service:
            if after_service or (n is not None and number is not None and n != number):
                chapter += 1
                breaks += 1
                number = None
            if n is not None:
                number = n
        after_service = service and bool(out)  # front matter before the first chapter is not a break
        out[sid] = chapter
    if not breaks:
        out = {sid: i // BLOCK for i, (sid, _t, _k) in enumerate(rows)}
    return out


def markup_order(db: sqlite3.Connection, pending: Iterable[int], state: ProgressState) -> list[int]:
    pending = list(dict.fromkeys(pending))
    if not pending:
        return []
    marks = ",".join("?" * len(pending))
    info = {sid: (mid, o) for sid, mid, o in db.execute(
        f"select id, material_id, ord from section where id in ({marks})", pending)}
    materials = {mid for mid, _o in info.values()}
    chapter: dict[int, int] = {}
    order: dict[int, int] = {}
    for mid in materials:
        chapter.update({sid: (mid, c) for sid, c in chapters(db, mid).items()})
        order.update({sid: o for sid, o in db.execute("select id, ord from section where material_id = ?", (mid,))})

    anchors = set(state.picked) | set(state.todo_task_sections) | ({state.current} if state.current else set())
    anchors &= set(chapter)
    anchor_chapters = {chapter[a] for a in anchors}
    prereqs = set()
    if anchors:
        am = ",".join("?" * len(anchors))
        prereqs = {b for (b,) in db.execute(f"select b from edge_sim where kind = 'prereq' and a in ({am})",
                                            list(anchors))}
    nxt = None
    last = state.current if state.current in chapter else (max(anchors, key=lambda a: order[a]) if anchors else None)
    if last is not None:
        later = [c for sid, c in chapter.items() if c[0] == chapter[last][0] and c[1] > chapter[last][1]
                 and c not in anchor_chapters]
        nxt = min(later) if later else None

    def key(sid: int) -> tuple:
        o = order.get(sid, 0)
        if sid in state.picked:
            return (0, o)
        if sid == state.current or sid in state.todo_task_sections:
            return (1, o)
        if chapter.get(sid) in anchor_chapters:
            starts = [order[a] for a in anchors if chapter[a] == chapter[sid]]
            return (2, 0 if o > min(starts) else 1, o)
        if sid in prereqs or sid in state.recent:
            return (3, o)
        if nxt is not None and chapter.get(sid) == nxt:
            return (4, o)
        return (5, o)

    return sorted(pending, key=key)
