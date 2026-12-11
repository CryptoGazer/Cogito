"""Hook decisions of the engine on a real library (P9, step 4): posts it must leave alone, borderline tech posts,
and the textbook's own questions posted as posts. Measures only: the engine's rules and thresholds are not touched.

Sets (tests/golden/library):
  offtopic   offtopic_posts.en.txt   120 everyday posts written for this check, never used for the background
  near       near_topic_posts.en.txt  20 posts that mention technology but are not study material
  neutral    data/neutral_posts.en.txt  the 300 posts the background (mu, sigma) is computed from: in-sample
  ontopic    openstax_cs.toml          44 retrieval questions; a show of an expected section is a hit

Every post is scored as the engine scores a screen: no reading context (every section weight 0.5), default
thresholds from config.toml, and a sweep over z_min and delta to show the trade-off.

  MOST_PROFILE=mac-m2-library MOST_DATA_DIR=<library> uv run python scripts/eval_hooks.py --out hooks.json
  uv run python scripts/eval_hooks.py --compare old.json new.json      # markdown tables, old vs new
  MOST_ENGINE="z_min=3.5" ... scripts/eval_hooks.py --z-min 2.5 3.5 --delta 1.5   # the run at 3.5, a sweep of two
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import math
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GOLD = ROOT / "tests" / "golden" / "library"
Z_MINS = [2.0, 2.5, 3.0, 3.5, 4.0]  # default grid of the sweep; --z-min and --delta replace it
DELTAS = [1.0, 1.5, 2.0]


def _lines(path: Path) -> list[str]:
    return [x.strip() for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def _num(x: float) -> float | None:
    return round(float(x), 4) if math.isfinite(x) else None


def _retrieve(texts, snap, emb, params, batch=32):
    from most.engine.retrieve import retrieve_batch
    from most.engine.types import Post

    out = []
    for i in range(0, len(texts), batch):
        out += retrieve_batch([Post(t) for t in texts[i:i + batch]], snap, emb, params)
    return out


def _decide(rs, snap, params) -> list[dict]:
    """What Engine.evaluate decides for each post alone, without a reading context."""
    from most.engine.progress import ProgressState, active_weights
    from most.engine.recommend.base import ThresholdRecommender
    from most.engine.score import score_batch

    w = active_weights(snap, ProgressState(), params)
    rec = ThresholdRecommender()
    out = []
    for res in score_batch(rs, w, snap, params):
        choice = rec.decide(res.scores, {})
        shown = res.scores[choice.section_idx] if choice.action == "show" else None
        out.append({"show": shown.title if shown else None, "route": shown.route if shown else None,
                    "z_best": _num(res.z_best), "z_eff": _num(res.z_eff), "reason": res.reason})
    return out


def _rates(sets: dict, decided: dict, cases) -> dict:
    out = {}
    for name in ("offtopic", "near", "neutral"):
        d = decided[name]
        out[f"{name}_show"] = sum(x["show"] is not None for x in d) / len(d)
    d = decided["ontopic"]
    hit = [x["show"] in c.expect for x, c in zip(d, cases)]
    wrong = [x["show"] is not None and not h for x, h in zip(d, hit)]
    out["ontopic_hit"] = sum(hit) / len(d)
    out["ontopic_wrong"] = sum(wrong) / len(d)
    out["ontopic_wait"] = 1 - out["ontopic_hit"] - out["ontopic_wrong"]
    return out


def run(args) -> dict:
    z_mins, deltas = args.z_min, args.delta
    import numpy as np

    from most.engine.progress import ProgressState
    from most.engine.types import Post
    from most.eval.retrieval import load_library_cases
    from most.library.background import load_neutral_posts
    from most.runtime import Runtime

    rt = Runtime.open()
    snap, emb, params = rt.snapshot, rt.embedder, rt.engine.params
    cases = load_library_cases(Path(args.cases), snap.titles)
    sets = {"offtopic": _lines(Path(args.offtopic)), "near": _lines(Path(args.near)),
            "neutral": load_neutral_posts(), "ontopic": [c.query for c in cases]}
    t0 = time.perf_counter()
    rs = {name: _retrieve(texts, snap, emb, params) for name, texts in sets.items()}
    embed_s = time.perf_counter() - t0
    n_posts = sum(len(v) for v in sets.values())
    decided = {name: _decide(r, snap, params) for name, r in rs.items()}

    # The batch path above must be the engine's own decision: check a sample against Engine.evaluate.
    mismatch = 0
    for name in sets:
        for text, d in list(zip(sets[name], decided[name]))[:8]:
            e = rt.engine.evaluate(Post(text), ProgressState())
            got = rt.snapshot.titles[list(rt.snapshot.section_ids).index(e.section_id)] if e.action == "show" else None
            mismatch += got != d["show"]

    # Where the expected section stands for each on-topic post: its z and its rank by z.
    pos = {t: i for i, t in enumerate(snap.titles)}
    z_rows = []
    for c, r in zip(cases, rs["ontopic"]):
        z = (r.s.astype(np.float64) - snap.mu) / snap.sigma
        z = np.where(np.isfinite(r.s) & ~snap.closed, z, -np.inf)
        best = max((pos[t] for t in c.expect), key=lambda i: z[i])
        z_rows.append({"id": c.id, "tags": list(c.tags), "z_expected": _num(z[best]),
                       "rank": int((z > z[best]).sum()) + 1})

    sweep = []
    for zm in z_mins:
        for dl in deltas:
            p = dataclasses.replace(params, z_min=zm, delta=dl)
            dec = {name: _decide(r, snap, p) for name, r in rs.items()}
            sweep.append({"z_min": zm, "delta": dl, **_rates(sets, dec, cases)})

    report = {
        "data_dir": os.environ.get("MOST_DATA_DIR", ""),
        "embed_model": emb.model_id, "sections": int(snap.n), "chunks": int(len(snap.chunk_embs)),
        "params": dataclasses.asdict(params), "embed_seconds": round(embed_s, 1), "posts": n_posts,
        "engine_check_mismatches": mismatch,
        "rates": _rates(sets, decided, cases),
        "shows": {name: [{"post": t, **d} for t, d in zip(sets[name], decided[name]) if d["show"] is not None]
                  for name in ("offtopic", "near", "neutral")},
        "ontopic": [{"id": c.id, "query": c.query, "tags": list(c.tags), "expect": list(c.expect), **d, **z}
                    for c, d, z in zip(cases, decided["ontopic"], z_rows)],
        "near": [{"post": t, **d} for t, d in zip(sets["near"], decided["near"])],
        "sweep": sweep,
    }
    return report


def _pct(x: float) -> str:
    return f"{100 * x:.1f} %"


def compare(old_path: Path, new_path: Path) -> None:
    old, new = (json.loads(Path(p).read_text(encoding="utf-8")) for p in (old_path, new_path))
    print("| | before (page cut) | after (heading cut) |\n|---|---|---|")
    print(f"| chunks | {old['chunks']} | {new['chunks']} |")
    for key, label in [("offtopic_show", "off-topic posts shown (120, never seen)"),
                       ("neutral_show", "background posts shown (300, in-sample)"),
                       ("near_show", "borderline tech posts shown (20)"),
                       ("ontopic_hit", "on-topic posts: right section shown (44)"),
                       ("ontopic_wrong", "on-topic posts: wrong section shown"),
                       ("ontopic_wait", "on-topic posts: nothing shown")]:
        print(f"| {label} | {_pct(old['rates'][key])} | {_pct(new['rates'][key])} |")
    print("\n| z_min | delta | off-topic shown, before → after | on-topic right, before → after | "
          "on-topic wrong, before → after |\n|---|---|---|---|---|")
    for a, b in zip(old["sweep"], new["sweep"]):
        print(f"| {a['z_min']} | {a['delta']} | {_pct(a['offtopic_show'])} → {_pct(b['offtopic_show'])} | "
              f"{_pct(a['ontopic_hit'])} → {_pct(b['ontopic_hit'])} | "
              f"{_pct(a['ontopic_wrong'])} → {_pct(b['ontopic_wrong'])} |")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default=str(GOLD / "openstax_cs.toml"))
    ap.add_argument("--offtopic", default=str(GOLD / "offtopic_posts.en.txt"))
    ap.add_argument("--near", default=str(GOLD / "near_topic_posts.en.txt"))
    ap.add_argument("--out")
    ap.add_argument("--z-min", type=float, nargs="+", default=Z_MINS,
                    help="thresholds of the sweep (the run itself uses config.toml, the profile or MOST_ENGINE)")
    ap.add_argument("--delta", type=float, nargs="+", default=DELTAS, help="peak margins of the sweep")
    ap.add_argument("--compare", nargs=2, metavar=("OLD", "NEW"))
    args = ap.parse_args()
    if args.compare:
        compare(*args.compare)
        return 0
    report = run(args)
    r = report["rates"]
    print(f"{report['sections']} sections, {report['chunks']} chunks, {report['posts']} posts embedded in "
          f"{report['embed_seconds']} s; engine check mismatches: {report['engine_check_mismatches']}")
    print(f"off-topic shown {_pct(r['offtopic_show'])} | background (in-sample) shown {_pct(r['neutral_show'])} | "
          f"borderline shown {_pct(r['near_show'])}")
    print(f"on-topic: right {_pct(r['ontopic_hit'])}, wrong {_pct(r['ontopic_wrong'])}, "
          f"nothing {_pct(r['ontopic_wait'])}")
    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
