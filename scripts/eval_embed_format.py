"""P5: does the screen text need the same input format as the library? Retrieval on the textbook's golden set
(tests/golden/library/openstax_cs.toml) for each format of the embedding input.

    asym         the profile as it is: an instruction before the query, a Subject/Material/Section header before a chunk
    query-plain  the query as bare text, chunks as they are (no re-indexing: the library's index is reused)
    plain        both bare: the same format on both sides (re-indexes a copy of the library into --work)

    MOST_PROFILE=mac-m2-library MOST_DATA_DIR=~/most-data-dev \\
        uv run python scripts/eval_embed_format.py --work /tmp/p5 asym query-plain plain

The embedding server must be running. The library in MOST_DATA_DIR is never written: a variant with
other chunk text is built in its own copy of most.db under --work.
"""
from __future__ import annotations

import argparse
import shutil
import time
from dataclasses import replace
from pathlib import Path

from most.__main__ import DEFAULT_LIBRARY_CASES
from most.config import load_config
from most.engine.snapshot import load_snapshot
from most.eval.retrieval import load_library_cases, run_library_retrieval
from most.library.ingest import embed_missing, rebuild_library
from most.models.client import make_embedder
from most.store.db import data_dir, open_db
from most.store.index import VectorIndex

VARIANTS = {
    "asym": lambda role: role,
    "query-plain": lambda role: replace(role, query_prefix=""),
    "plain": lambda role: replace(role, query_prefix="", doc_prefix=""),
}


def run(name: str, profile, base_dir: Path, work: Path):
    role = profile.roles["embed"]
    variant = VARIANTS[name](role)
    emb = make_embedder(replace(profile, roles={**profile.roles, "embed": variant}))
    if variant.doc_prefix == role.doc_prefix:  # same chunk vectors: read the library as it is
        db, root = open_db(base_dir / "most.db"), base_dir
        base_id = make_embedder(profile).model_id
        snap = load_snapshot(db, VectorIndex(root, base_id, emb.dimensions))
    else:
        root = work / name
        root.mkdir(parents=True, exist_ok=True)
        if not (root / "most.db").exists():
            shutil.copy2(base_dir / "most.db", root / "most.db")
        db = open_db(root / "most.db")
        index = VectorIndex(root, emb.model_id, emb.dimensions)
        t0 = time.perf_counter()

        def report(step, done, total):
            if step == "embed" and done % 256 == 0:
                print(f"  {name}: embed {done}/{total}  {time.perf_counter() - t0:.0f}s", flush=True)
        embed_missing(db, emb, index, report)
        rebuild_library(db, emb, index, report)
        print(f"  {name}: index ready in {time.perf_counter() - t0:.0f}s", flush=True)
        snap = load_snapshot(db, index)
    cases = load_library_cases(DEFAULT_LIBRARY_CASES, snap.titles)
    rep = run_library_retrieval(cases, snap, emb)
    db.close()
    return rep


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("variants", nargs="+", choices=sorted(VARIANTS))
    ap.add_argument("--work", type=Path, required=True, help="where re-indexed copies of the library go")
    args = ap.parse_args()
    profile, base = load_config().profile, data_dir()
    rows = []
    for name in args.variants:
        rep = run(name, profile, base, args.work)
        rows.append((name, rep))
        tags = "  ".join(f"{t} {v:.2f}" for t, v in rep.by_tag.items())
        print(f"{name:<12} recall@1 {rep.recall1:.3f}  recall@3 {rep.recall3:.3f}  MRR {rep.mrr:.3f}  "
              f"p50 {rep.query_p50_ms:.0f}ms   recall@3 by tag: {tags}", flush=True)
        for r in rep.results:
            if r.rank is None or r.rank > 1:
                print(f"    rank {r.rank or '-':>2}  {r.case.id}: {r.case.query[:60]!r} -> {r.top[0][0] if r.top else '-'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
