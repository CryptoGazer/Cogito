"""Section background (docs/3-architecture.md, section 4, rule 2).

For each section: how similar it usually is to posts about nothing — mean and spread over
300 neutral posts. The engine then measures similarity in units of this background,
so "magnet" sections that resemble everything need a bigger margin.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from most.models.client import Embedder
from most.store.index import VectorIndex
from most.resources import resource

NEUTRAL_PATH = resource("data/neutral_posts.en.txt", "neutral_posts.en.txt")  # checkout or wheel (#57)


def load_neutral_posts(path: Path = NEUTRAL_PATH) -> list[str]:
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def neutral_matrix(embedder: Embedder, index: VectorIndex) -> np.ndarray:
    """Embeddings of the neutral posts for this model; computed once and cached in the index."""
    if index.exists("neutral"):
        return index.load("neutral")
    m = embedder.embed_queries(load_neutral_posts())
    index.save("neutral", m)
    return m


def section_max(sims: np.ndarray, chunk_section_idx: np.ndarray, n_sections: int) -> np.ndarray:
    """sims: (queries, chunks) -> (queries, sections), max over each section's chunks; -inf if none."""
    out = np.full((n_sections, sims.shape[0]), -np.inf, dtype=np.float32)
    if sims.shape[1]:
        np.maximum.at(out, chunk_section_idx, sims.T)
    return out.T


def section_background(chunk_embs: np.ndarray, chunk_section_idx: np.ndarray, neutral: np.ndarray,
                       n_sections: int, sigma_floor: float) -> tuple[np.ndarray, np.ndarray]:
    per = section_max(neutral @ chunk_embs.T, chunk_section_idx, n_sections)  # (posts, sections)
    empty = np.all(np.isneginf(per), axis=0)
    per = np.where(np.isneginf(per), 0.0, per)
    mu = per.mean(axis=0).astype(np.float32)
    sigma = np.maximum(per.std(axis=0), sigma_floor).astype(np.float32)
    mu[empty], sigma[empty] = 0.0, 1.0
    return mu, sigma
