"""Deterministic fake models for tests and for the UI before a model server exists."""
from __future__ import annotations

import hashlib
import re

import numpy as np

_WORD = re.compile(r"[^\W_]+")   # letters and digits of any alphabet (same as [a-z0-9]+ on ASCII text)


def _bucket(word: str, dim: int) -> int:
    return int.from_bytes(hashlib.blake2b(word.encode(), digest_size=4).digest(), "little") % dim


class FakeEmbedder:
    """Bag of words hashed into `dim` buckets, unit-normalized. Same text -> same vector, always."""

    dim = 256
    dimensions = dim

    def __init__(self, model_id: str = "fake-embed-256"):
        self.model_id = model_id

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim, dtype=np.float32)
        for w in _WORD.findall(text.lower()):
            v[_bucket(w, self.dim)] += 1.0
        n = float(np.linalg.norm(v))
        return v / n if n > 0 else v

    def embed_docs(self, texts: list[str], titles: list[str], subjects: list[str] | None = None,
                   materials: list[str] | None = None) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        return np.stack([self._vec(t) for t in texts])

    def embed_query(self, text: str) -> np.ndarray:
        return self._vec(text)

    def embed_queries(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        return np.stack([self._vec(t) for t in texts])
