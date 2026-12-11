"""How soon the person gets what they read now: book order vs most.library.markup_priority (approach 1).

No model: the time of one section is given (from scripts/bench_markup.py). For each reading position
(a section the person is in), the queue of all content sections is simulated both ways and the time
until the section, its chapter and the next chapter are marked up is printed. With N sections in
flight (server --parallel N) each takes longer, and the k-th in the queue is ready after
ceil(k / N) section times.

    uv run python scripts/bench_markup_order.py --run 63.7:1 --run 108:4
    ... --at "5.5 Memory Hierarchy" --at "11.1 Modern Web Applications Architectures"
"""
from __future__ import annotations

import argparse
import math
import sqlite3
from pathlib import Path

from most.engine.progress import ProgressState
from most.library.markup_priority import chapters, markup_order


def minutes(s: float) -> str:
    return f"{s / 60:5.1f} min"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", type=Path, default=Path.home() / "most-data-dev" / "most.db")
    ap.add_argument("--material", type=int, default=1)
    ap.add_argument("--run", action="append", metavar="SECONDS:N",
                    help="seconds one section takes with N in flight (repeatable; default 35:1)")
    ap.add_argument("--at", action="append", default=[], help="title of the section read now (repeatable)")
    args = ap.parse_args()
    db = sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)
    pending = [r[0] for r in db.execute(
        "select id from section where material_id=? and exists (select 1 from chunk where section_id=section.id) "
        "order by ord, id", (args.material,))]
    title = dict(db.execute("select id, title from section where material_id=?", (args.material,)).fetchall())
    ch = chapters(db, args.material)
    at = [sid for t in args.at for sid, tt in title.items() if tt == t] or \
         [pending[len(pending) * k // 5] for k in (1, 2, 3, 4)]
    print(f"{len(pending)} sections to mark up, {len(set(ch[s] for s in pending))} chapters")
    for run in args.run or ["35:1"]:
        seconds, _, n = run.partition(":")
        seconds, workers = float(seconds), int(n or 1)

        def ready(k: int) -> float:  # the k-th section of the queue (from 1)
            return math.ceil(k / workers) * seconds

        print(f"\n--- {seconds:.0f} s per section, {workers} at once: whole book {minutes(ready(len(pending)))}")
        print(f"{'reading now':<48} {'queue':<9} {'this section':>12} {'its chapter':>12} {'+ next chapter':>15}")
        for cur in at:
            chapter = [s for s in pending if ch[s] == ch[cur]]
            nxt_ch = min((ch[s] for s in pending if ch[s] > ch[cur]), default=None)
            nxt = [s for s in pending if ch[s] == nxt_ch]
            state = ProgressState(current=cur, picked=frozenset(), todo_task_sections=frozenset(), recent=frozenset())
            for name, order in (("book", pending), ("priority", markup_order(db, pending, state))):
                pos = {s: i + 1 for i, s in enumerate(order)}
                print(f"{title[cur][:48]:<48} {name:<9} {minutes(ready(pos[cur])):>12} "
                      f"{minutes(ready(max(pos[s] for s in chapter))):>12} "
                      f"{minutes(ready(max(pos[s] for s in chapter + nxt))):>15}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
