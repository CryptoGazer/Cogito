"""Variant 2: Personalized PageRank over the library graph (docs/3-architecture.md, «Рекомендатель»).

The post's evidence per section is the start distribution; the walk follows the similarity edges (embeddings) and
the markup's links (prerequisite, same method), restarting at the start with probability `restart`. Only sections
the post already passed the background for can be shown, so it re-ranks the threshold's candidates by the support
of their neighbours and never shows more often than the threshold. No data needed: it works from the first post.
"""
from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from most.engine.recommend.base import Choice
from most.engine.types import SectionScore


class PageRankRecommender:
    name = "pagerank"

    def __init__(self, section_ids: Sequence[int], edges: Sequence[tuple[int, int, float]],
                 restart: float = 0.15, steps: int = 100, tol: float = 1e-10, tie: float = 0.1):
        self.pos = {int(s): i for i, s in enumerate(section_ids)}
        n = len(self.pos)
        e = [(i, j, float(w)) for i, j, w in edges if i != j and w > 0]
        src = np.array([i for i, j, _ in e] + [j for i, j, _ in e], dtype=np.int64)  # undirected: a link helps both
        dst = np.array([j for i, j, _ in e] + [i for i, j, _ in e], dtype=np.int64)
        w = np.array([x for *_, x in e] * 2, dtype=np.float64)
        deg = np.bincount(src, weights=w, minlength=n)
        alone = np.flatnonzero(deg == 0)  # a section without links keeps its own evidence
        self.src = np.concatenate([src, alone])
        self.dst = np.concatenate([dst, alone])
        self.w = np.concatenate([w / deg[src] if len(src) else w, np.ones(len(alone))])
        self.n, self.restart, self.steps, self.tol, self.tie = n, restart, steps, tol, tie

    def rank(self, start: np.ndarray) -> np.ndarray:
        r = start.copy()
        for _ in range(self.steps):
            walk = np.bincount(self.dst, weights=r[self.src] * self.w, minlength=self.n)
            nxt = self.restart * start + (1 - self.restart) * walk
            if np.abs(nxt - r).sum() < self.tol:
                return nxt
            r = nxt
        return r

    def decide(self, scores: list[SectionScore], ctx: dict) -> Choice:
        cand = [k for k, s in enumerate(scores) if s.e > 0 and s.section_id in self.pos]
        if not cand:
            return Choice("wait", None, 1.0)
        start = np.zeros(self.n)
        for k in cand:
            start[self.pos[scores[k].section_id]] = scores[k].e
        r = self.rank(start / start.sum())
        # the graph settles a near tie only: a linked section leaks mass to its neighbours while one without links
        # keeps all of it, so the mass alone would let a weaker lone section beat a clearly stronger linked one
        top_e = max(scores[k].e for k in cand)
        cand = [k for k in cand if scores[k].e >= top_e * (1 - self.tie)]  # within 10 % of the best
        mass = {k: float(r[self.pos[scores[k].section_id]]) for k in cand}
        best = min(cand, key=lambda k: (-mass[k], -scores[k].e, -scores[k].w, scores[k].section_id))
        return Choice("show", best, mass[best] / sum(mass.values()))
