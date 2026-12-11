"""Vector index on disk: index/<embed_model_id>/<name>.npy (docs/3-architecture.md, section 2).

Vectors of different embedding models never mix: each model has its own folder.
"""
from __future__ import annotations

import re
import threading
from pathlib import Path

import numpy as np

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")
_VECTORS = frozenset({"chunks", "sections", "neutral", "summaries", "vibes"})

# One process, many threads (API requests, ingest, the markup service's background refresh). On Windows a file
# that is being read cannot be replaced, and a reader must not see half of a rebuild: every file operation, and
# every operation over several files (rebuild, export, import, loading a snapshot), holds this lock.
LOCK = threading.RLock()


class VectorIndexError(ValueError):
    pass


class VectorIndex:
    def __init__(self, root: Path, model_id: str, dimensions: int | None = None):
        self.model_id = model_id
        self.dimensions = dimensions
        self.dir = Path(root) / "index" / _UNSAFE.sub("_", model_id)

    def _path(self, name: str) -> Path:
        return self.dir / f"{name}.npy"

    def save(self, name: str, arr: np.ndarray) -> None:
        self._validate(name, arr)
        with LOCK:
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp = self.dir / f"{name}.tmp.npy"
            np.save(tmp, arr)
            tmp.replace(self._path(name))

    def load(self, name: str) -> np.ndarray:
        with LOCK:
            arr = np.load(self._path(name), allow_pickle=False)
        self._validate(name, arr)
        return arr

    def exists(self, name: str) -> bool:
        return self._path(name).exists()

    def load_aligned(self, ids: str, *names: str) -> dict[str, np.ndarray] | None:
        """`ids` and the arrays that hold one row per id (those of `names` that exist), or None when their lengths
        differ: a write stopped between two files (docs/bugs.md #44), and rows can no longer be matched to ids.
        The caller then starts that group again instead of crashing; an absent `ids` file gives {}."""
        with LOCK:
            if not self.exists(ids):
                return {}
            group = {ids: self.load(ids)} | {n: self.load(n) for n in names if self.exists(n)}
        if any(len(a) != len(group[ids]) for a in group.values()):
            return None
        return group

    def _validate(self, name: str, arr: np.ndarray) -> None:
        if name not in _VECTORS or self.dimensions is None:
            return
        if arr.ndim != 2 or arr.shape[1] != self.dimensions:
            raise VectorIndexError(f"{name} for {self.model_id!r} must have dimension "
                                   f"{self.dimensions}, got shape {arr.shape}")
