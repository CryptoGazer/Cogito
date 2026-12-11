"""Recommender protocol and variant 0 (threshold). Variants 2 and 5 come last (M5)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from most.engine.types import SectionScore


@dataclass(frozen=True)
class Choice:
    action: str              # show | wait
    section_idx: int | None  # index into the scores list given to decide()
    prob: float              # probability this choice had under the policy


class Recommender(Protocol):
    name: str

    def decide(self, scores: list[SectionScore], ctx: dict) -> Choice: ...


class ThresholdRecommender:
    """Variant 0: show the section with the largest evidence if it is positive."""

    name = "v0"

    def decide(self, scores: list[SectionScore], ctx: dict) -> Choice:
        if not scores:
            return Choice("wait", None, 1.0)
        best = min(range(len(scores)), key=lambda i: (-scores[i].e, -scores[i].w, scores[i].section_id))
        if scores[best].e > 0:
            return Choice("show", best, 1.0)
        return Choice("wait", None, 1.0)
