"""Similarity graph between sections (docs/3-architecture.md, section 3, step 5)."""
from __future__ import annotations

import numpy as np


def sim_edges(section_vecs: np.ndarray, k: int = 5, min_cos: float = 0.3) -> list[tuple[int, int, float]]:
    """k nearest neighbours of each section with cosine >= min_cos; undirected, (a, b) with a < b."""
    n = section_vecs.shape[0]
    if n < 2:
        return []
    sims = section_vecs @ section_vecs.T
    np.fill_diagonal(sims, -np.inf)
    edges: dict[tuple[int, int], float] = {}
    for i in range(n):
        for j in np.argsort(-sims[i])[:k]:
            c = float(sims[i, j])
            if c >= min_cos:
                edges[(min(i, int(j)), max(i, int(j)))] = c
    return [(a, b, w) for (a, b), w in sorted(edges.items())]
