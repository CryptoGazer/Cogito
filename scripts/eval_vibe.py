"""How well the vibe of a subject (library/vibe.py) matches a person's judgement of how subjects are studied.

    MOST_PROFILE=mac-m2-library uv run python scripts/eval_vibe.py --out vibe.json
        the public set (tests/golden/vibe/subjects.toml): the setup model describes each subject from its books and
        section titles; vibe = the vector of that description; topic = the mean vector of its section titles
    MOST_PROFILE=mac-m2-library MOST_DATA_DIR=<library> uv run python scripts/eval_vibe.py --library
        the subjects of a library: descriptions are written into it (never over one the person wrote), then the
        closeness table of the hub (GET /api/subjects/similarity) is printed

Needs the setup (markup) and the embed servers of the profile. Checks of the public set: a triplet [A, B, C] holds
when A is closer to B than to C; nearest holds when the closest other subject is the expected one.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from most.config import load_config
from most.library.markup import describe_style
from most.library.vibe import embed_vibes, generate_vibe, subject_similarity, vibe_role
from most.models.client import ModelClient, make_embedder
from most.store.db import data_dir, open_db
from most.store.index import VectorIndex

CASES = Path(__file__).resolve().parents[1] / "tests" / "golden" / "vibe" / "subjects.toml"


def _unit(m: np.ndarray) -> np.ndarray:
    return m / np.linalg.norm(m, axis=-1, keepdims=True)


def _short(name: str) -> str:
    return "".join(w[0] for w in name.split()) if len(name) > 12 else name


def _matrix(names: list[str], m: np.ndarray) -> str:
    head = "| | " + " | ".join(_short(n) for n in names) + " |\n|---|" + "---|" * len(names) + "\n"
    return head + "\n".join(f"| {n} | " + " | ".join(f"{v:.2f}" for v in row) + " |" for n, row in zip(names, m))


def public(args, cfg, client, emb) -> dict:
    data = tomllib.loads(Path(args.cases).read_text(encoding="utf-8"))
    subjects = data["subject"]
    names = [s["name"] for s in subjects]
    texts = ["Books: " + "; ".join(s["books"]) + "\nSections: " + "; ".join(s["sections"]) for s in subjects]
    t0 = time.perf_counter()
    with ThreadPoolExecutor(args.workers) as pool:
        role = vibe_role(cfg.profile.roles)
        styles = list(pool.map(lambda nt: describe_style(client, *nt, role=role), zip(names, texts)))
    describe_s = time.perf_counter() - t0
    vibe = _unit(np.asarray(emb.embed_queries(styles), dtype=np.float64))
    topic = _unit(np.asarray([np.mean(emb.embed_docs(s["sections"], s["sections"], subjects=[s["name"]] * len(s["sections"]),
                                                     materials=[s["books"][0]] * len(s["sections"])), axis=0)
                              for s in subjects], dtype=np.float64))
    w = cfg.library.vibe_weight
    sims = {"vibe": vibe @ vibe.T, "topic": topic @ topic.T}
    sims["combined"] = w * sims["vibe"] + (1 - w) * sims["topic"]
    pos = {n: i for i, n in enumerate(names)}

    def nearest_of(m: np.ndarray, i: int) -> str:
        row = m[i].copy()
        row[i] = -np.inf
        return names[int(np.argmax(row))]

    triplets = []
    for a, b, c in data["expect"]["triplets"]:
        ia, ib, ic = pos[a], pos[b], pos[c]
        triplets.append({"triplet": [a, b, c], **{k: {"holds": bool(m[ia, ib] > m[ia, ic]), "margin": float(m[ia, ib] - m[ia, ic])}
                                                   for k, m in sims.items()}})
    nearest = [{"subject": n, "expected": e, **{k: nearest_of(m, pos[n]) for k, m in sims.items()}}
               for n, e in data["expect"]["nearest"].items()]
    score = {k: {"triplets": sum(t[k]["holds"] for t in triplets) / len(triplets),
                 "nearest": sum(r[k] == r["expected"] for r in nearest) / len(nearest)} for k in sims}
    return {"subjects": names, "styles": dict(zip(names, styles)), "vibe_weight": w, "describe_seconds": round(describe_s, 1),
            "matrices": {k: m.round(4).tolist() for k, m in sims.items()}, "triplets": triplets, "nearest": nearest,
            "score": score}


def print_public(r: dict) -> None:
    print(f"\nDescriptions ({len(r['subjects'])} subjects, {r['describe_seconds']} s):")
    for n, s in r["styles"].items():
        print(f"  {n}: {s}")
    names = r["subjects"]
    for k in ("vibe", "topic", "combined"):
        print(f"\n{k} closeness:\n" + _matrix(names, np.asarray(r["matrices"][k])))
    print("\n| triplet: A is studied more like B than like C | vibe | topic | combined |\n|---|---|---|---|")
    mark = lambda x: f"{'✓' if x['holds'] else '✗'} {x['margin']:+.2f}"  # noqa: E731
    for t in r["triplets"]:
        a, b, c = t["triplet"]
        print(f"| {a} → {b} rather than {c} | {mark(t['vibe'])} | {mark(t['topic'])} | {mark(t['combined'])} |")
    print("\n| subject | expected nearest | by vibe | by topic | combined |\n|---|---|---|---|---|")
    for n in r["nearest"]:
        cell = lambda k: f"{'✓' if n[k] == n['expected'] else '✗'} {n[k]}"  # noqa: E731
        print(f"| {n['subject']} | {n['expected']} | {cell('vibe')} | {cell('topic')} | {cell('combined')} |")
    print("\n| score | vibe | topic | combined |\n|---|---|---|---|")
    for what in ("triplets", "nearest"):
        print(f"| {what} | " + " | ".join(f"{r['score'][k][what]:.0%}" for k in ("vibe", "topic", "combined")) + " |")


def library(args, cfg, client, emb) -> dict:
    db = open_db()
    db.row_factory = sqlite3.Row
    index = VectorIndex(data_dir(), emb.model_id, emb.dimensions)
    written = []
    for sid, name, source in db.execute("select id, name, vibe_source from subject order by id").fetchall():
        if source != "user" and generate_vibe(db, client, sid, role=vibe_role(cfg.profile.roles)):
            written.append(name)
    embed_vibes(db, emb, index)
    table = subject_similarity(db, index, cfg.library.vibe_weight)
    styles = {r["name"]: (r["vibe_text"], r["vibe_source"]) for r in db.execute("select name, vibe_text, vibe_source from subject")}
    return {"written": written, "styles": styles, **table}


def print_library(r: dict) -> None:
    print("\nDescriptions:")
    for n, (text, source) in r["styles"].items():
        print(f"  {n} ({source or 'none'}): {text}")
    names = [s["name"] for s in r["subjects"]]
    for k in ("vibe", "topic", "combined"):
        m = np.asarray([[np.nan if v is None else v for v in row] for row in r[k]], dtype=float)
        print(f"\n{k} closeness (vibe_weight {r['vibe_weight']}):\n" + _matrix(names, m))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cases", default=str(CASES))
    ap.add_argument("--library", action="store_true", help="the subjects of the library in MOST_DATA_DIR")
    ap.add_argument("--workers", type=int, default=4, help="descriptions at once (the setup server's slots)")
    ap.add_argument("--out")
    args = ap.parse_args()
    cfg = load_config()
    client, emb = ModelClient(cfg.profile), make_embedder(cfg.profile)
    if args.library:
        r = library(args, cfg, client, emb)
        print_library(r)
    else:
        r = public(args, cfg, client, emb)
        print_public(r)
    if args.out:
        Path(args.out).write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
