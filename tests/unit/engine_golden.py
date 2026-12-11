"""Golden cases for the engine: fixed answers recorded from the one-post engine before the batch rewrite.

Regenerate only on a deliberate change of the engine's rules:
    uv run python -m tests.unit.engine_golden
"""
from __future__ import annotations

import dataclasses
import json
import pathlib
import random
import zlib

import numpy as np

from most.config import EngineParams
from most.engine.pipeline import decision_to_json
from most.engine.progress import ProgressState
from most.engine.types import Post
from tests.unit.engine_fixtures import LIB, make_snapshot

PATH = pathlib.Path(__file__).parent / "data" / "engine_golden.json"
VOCAB = ("rsa prime modulus key private public cipher fourier cosine sine wave signal frequency "
         "matrix vector eigenvalue graph node edge tree proof lemma theorem integral derivative limit "
         "cat pizza music beach game movie love today honestly vibe").split()
EXTRA = ["", "   ", "🙂🙂 lol", "e^{i\\pi} + 1 = 0", "when you lose your private key and realize math doesn't forgive",
         "honestly the heat today is unreal", "x" * 50, "ünïcödé ключ шифр"]


def cases(n: int = 160) -> list[dict]:
    rnd = random.Random(20261209)
    out: list[dict] = []
    for k in range(n):
        if k % 4 == 0:
            lib = [list(x) for x in LIB]
        else:
            pool = [" ".join(rnd.choices(VOCAB, k=rnd.randint(3, 12))) for _ in range(rnd.randint(2, 4))]
            lib = [[rnd.randint(1, 2), f"Section {i} {rnd.choice(VOCAB)}",
                    [rnd.choice(pool) if rnd.random() < 0.6 else " ".join(rnd.choices(VOCAB, k=rnd.randint(3, 12)))
                     for _ in range(rnd.randint(1, 3))]] for i in range(rnd.randint(1, 8))]
        closed = [t for _, t, _ in lib if rnd.random() < 0.2]
        src = rnd.choice([c for _, _, cs in lib for c in cs]).split()
        kind = rnd.choice(["exact", "partial", "partial", "words", "extra"])
        if kind == "exact":
            text = " ".join(src)
        elif kind == "partial":
            text = " ".join(rnd.sample(src, rnd.randint(1, len(src))) + rnd.choices(VOCAB, k=rnd.randint(0, 6)))
        elif kind == "words":
            text = " ".join(rnd.choices(VOCAB, k=rnd.randint(1, 14)))
        else:
            text = rnd.choice(EXTRA)
        topic = rnd.choice(["", "", "cryptography", "signals"])
        formulas = rnd.choice([[], [], ["a^2+b^2=c^2"], ["c \\equiv m^e \\pmod n"]])
        picked = sorted(rnd.sample(range(1, len(lib) + 1), rnd.randint(0, min(2, len(lib)))))
        lam = rnd.choice([0.0, 0.0, 0.5])
        history = [[90.0, {str(rnd.randint(1, len(lib))): round(rnd.uniform(0.1, 3.0), 3)}]
                   for _ in range(rnd.randint(0, 3))]
        out.append({"lib": lib, "closed": closed, "text": text, "topic": topic, "formulas": formulas,
                    "picked": picked, "lam": lam, "history": history})
    return out


def snapshot_for(case: dict):
    lib = [(m, t, tuple(cs)) for m, t, cs in case["lib"]]
    snap = make_snapshot(lib, closed=tuple(case["closed"]))
    # Same trick as the invariant tests: a per-case background spread puts z in the working range.
    spread = 0.02 + (zlib.crc32(case["text"].encode("utf-8", "surrogatepass")) % 20) / 100
    return dataclasses.replace(snap, sigma=np.maximum(snap.sigma, spread).astype(np.float32))


def inputs(case: dict):
    post = Post(case["text"], topic=case["topic"], formulas=tuple(case["formulas"]))
    state = ProgressState(picked=frozenset(case["picked"]))
    params = EngineParams(lam=case["lam"], w_mid=0.5, w_min=0.1)  # recorded with the weighted mode (off by default since 2026-12-11)
    history = [(t, {int(k): v for k, v in e.items()}) for t, e in case["history"]]
    return post, state, params, history


def compact(decision) -> dict:
    d = decision_to_json(decision)
    t = d["trace"]
    return {"action": d["action"], "reason": d["reason"], "section_id": d["section_id"], "chunk_id": d["chunk_id"],
            "prob": d["prob"], "query_text": t["query_text"], "median_z": t["median_z"], "peak": t["peak"],
            "hits": [[h["term"], h["section_id"], h["weight"]] for h in t["term_hits"]],
            "top": [[s["section_id"], s["s"], s["z"], s["w"], s["e"], s["best_chunk_id"], s["route"]] for s in t["top"]],
            "rules": [[r["name"], r["passed"], r["detail"]] for r in t["rules"]]}


def answer(case: dict) -> dict:
    from most.engine.pipeline import Engine
    from most.engine.recommend.base import ThresholdRecommender
    from most.models.fake import FakeEmbedder
    post, state, params, history = inputs(case)
    eng = Engine(snapshot_for(case), FakeEmbedder(), ThresholdRecommender(), params)
    return compact(eng.evaluate(post, state, history=history, now=100.0))


if __name__ == "__main__":
    cs = cases()
    PATH.parent.mkdir(exist_ok=True)
    PATH.write_text(json.dumps([{"case": c, "answer": answer(c)} for c in cs], ensure_ascii=False, indent=0),
                    encoding="utf-8")
    shows = sum(1 for c in cs if answer(c)["action"] == "show")
    print(f"wrote {PATH} ({len(cs)} cases, {shows} show)")
