"""Case set and metrics for the engine (docs/4-dev-plan.md, T2.8).

A case: a post, where the person is in their study ("at" — parts of section titles), and the
expected result: a section title or "none". Metrics:
  hit1            — shown section == expected, over cases expecting a section
  hit3            — expected section among the 3 most similar (raw s), over the same cases
  false_show_rate — any show where "none" was expected
  by_tag          — pass rate per tag
"""
from __future__ import annotations

import dataclasses
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from most.config import EngineParams
from most.engine.pipeline import Engine
from most.engine.progress import ProgressState
from most.engine.recommend import make_recommender
from most.engine.retrieve import retrieve
from most.engine.snapshot import LibrarySnapshot
from most.engine.types import Post, SectionScore
from most.models.client import Embedder

TAGS = ("direct", "no_term", "trap", "off_topic", "formula", "short", "lang")


@dataclass(frozen=True)
class Case:
    id: str
    post: str
    expect: str
    topic: str = ""
    formulas: tuple[str, ...] = ()
    at: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class CaseResult:
    case: Case
    got: str
    passed: bool
    reason: str
    in_top3: bool
    top: tuple[SectionScore, ...]


@dataclass
class Report:
    results: list[CaseResult]
    hit1: float
    hit3: float
    false_show_rate: float
    by_tag: dict[str, float] = field(default_factory=dict)


def load_cases(path: Path) -> list[Case]:
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    out = []
    for c in data.get("case", []):
        bad = [t for t in c.get("tags", []) if t not in TAGS]
        if bad:
            raise ValueError(f"case {c.get('id')}: unknown tags {bad}; allowed {TAGS}")
        out.append(Case(id=c["id"], post=c["post"], expect=c["expect"], topic=c.get("topic", ""),
                        formulas=tuple(c.get("formulas", ())), at=tuple(c.get("at", ())), tags=tuple(c.get("tags", ()))))
    return out


def _picked(snap: LibrarySnapshot, needles: tuple[str, ...]) -> frozenset[int]:
    return frozenset(int(i) for i, t in zip(snap.section_ids, snap.titles)
                     if any(n.lower() in t.lower() for n in needles))


def _rate(xs: list[bool]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def run_cases(engine: Engine, snap: LibrarySnapshot, cases: list[Case]) -> Report:
    titles = dict(zip(snap.section_ids.tolist(), snap.titles))
    results = []
    for c in cases:
        post = Post(c.post, topic=c.topic, formulas=c.formulas)
        d = engine.evaluate(post, ProgressState(picked=_picked(snap, c.at)))
        got = titles.get(d.section_id, "none") if d.action == "show" else "none"
        in_top3 = False
        if c.expect != "none" and snap.n:
            r = retrieve(post, snap, engine.embedder, engine.params)
            in_top3 = c.expect in [snap.titles[i] for i in np.argsort(-r.s)[:3]]
        results.append(CaseResult(c, got, got == c.expect, d.reason, in_top3, d.trace.top[:5]))
    expecting = [r for r in results if r.case.expect != "none"]
    none_cases = [r for r in results if r.case.expect == "none"]
    by_tag = {t: _rate([r.passed for r in results if t in r.case.tags])
              for t in TAGS if any(t in r.case.tags for r in results)}
    return Report(results, _rate([r.passed for r in expecting]), _rate([r.in_top3 for r in expecting]),
                  _rate([r.got != "none" for r in none_cases]), by_tag)


def sweep(snap: LibrarySnapshot, embedder: Embedder, cases: list[Case], base: EngineParams,
          z_mins: list[float], deltas: list[float], recommender: str = "v0") -> list[dict]:
    rows = []
    for z in z_mins:
        for dlt in deltas:
            p = dataclasses.replace(base, z_min=z, delta=dlt)
            rep = run_cases(Engine(snap, embedder, make_recommender(recommender, snap), p), snap, cases)
            trap = [r for r in rep.results if "trap" in r.case.tags]
            rows.append({"z_min": z, "delta": dlt, "hit1": rep.hit1, "hit3": rep.hit3,
                         "false_show_rate": rep.false_show_rate,
                         "trap_false_rate": _rate([r.got != "none" and not r.passed for r in trap])})
    return rows
