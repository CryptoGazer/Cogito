"""Engine data types (docs/4-dev-plan.md, T2.1). No logic here."""
from __future__ import annotations

from dataclasses import dataclass

from most.config import EngineParams

REASONS = ("ok", "no_text", "no_library", "model_error", "below_background",
           "no_peak", "short_text", "weak_term_only", "all_closed")


@dataclass(frozen=True)
class Post:
    text: str
    topic: str = ""
    formulas: tuple[str, ...] = ()
    kind: str = "other"
    source: str = "manual"
    dwell_s: float = 0.0
    ts: float = 0.0


@dataclass(frozen=True)
class TermHit:
    term: str
    section_id: int
    weight: float
    start: int
    end: int


@dataclass(frozen=True)
class SectionScore:
    section_id: int
    title: str
    s: float
    z: float
    w: float
    e: float
    best_chunk_id: int
    page: int
    route: str  # embed | term | none


@dataclass(frozen=True)
class RuleResult:
    name: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class Trace:
    query_text: str
    term_hits: tuple[TermHit, ...]
    top: tuple[SectionScore, ...]
    median_z: float
    peak: float
    rules: tuple[RuleResult, ...]
    params: EngineParams


@dataclass(frozen=True)
class Decision:
    action: str  # show | wait
    reason: str  # one of REASONS
    section_id: int | None
    chunk_id: int | None
    policy: str
    prob: float
    trace: Trace


@dataclass(frozen=True)
class ScreenDecision:
    decision: Decision            # the screen's answer: the chosen item's decision
    item: int | None              # index of that item in the posts given; None if no item has text
    items: tuple[Decision, ...]   # every item's decision, as if it were alone on the screen
