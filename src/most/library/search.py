"""Search over the library's fragments, for the hub's Search screen: the fragments whose meaning is
closest to a query. Raw similarity, no engine rules: it answers "where in my books is this", not
"is this a hook"."""
from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np

from most.engine.retrieve import content_words, similarities
from most.engine.snapshot import LibrarySnapshot
from most.models.client import Embedder, ModelError


@dataclass(frozen=True)
class ChunkHit:
    index: int      # row in snapshot.chunk_embs
    chunk_id: int
    score: float    # cosine, -1..1


def search_chunks(query: str, snap: LibrarySnapshot, embedder: Embedder, k: int = 10,
                  material_ids: set[int] | None = None) -> list[ChunkHit]:
    if not query.strip() or not len(snap.chunk_embs):
        return []
    q = np.asarray(embedder.embed_queries([query]), dtype=np.float32)
    if q.ndim != 2 or q.shape[1] != snap.chunk_embs.shape[1]:
        raise ModelError(f"embed: query dimension {q.shape} does not match index dimension "
                         f"{snap.chunk_embs.shape[1]}")
    # the same product as the engine's, so a fragment scores the same in search and in a probe
    sims = similarities(q, snap.chunk_embs)[0]
    if material_ids is not None:
        allowed = np.isin(snap.material_ids[snap.chunk_section_idx], list(material_ids))
        sims = np.where(allowed, sims, -np.inf)
    order = [int(i) for i in np.argsort(-sims, kind="stable")[:k] if np.isfinite(sims[i])]
    return [ChunkHit(i, int(snap.chunk_ids[i]), float(sims[i])) for i in order]


def snippet(text: str, query: str, width: int = 220) -> str:
    """About `width` characters of `text` around the first query word it contains, with … where cut."""
    t = " ".join(text.split())
    if len(t) <= width:
        return t
    low = t.lower()
    starts = [m.start() for w in content_words(query) for m in [re.search(rf"\b{re.escape(w)}", low)] if m]
    if not starts:
        return t[:width].rsplit(" ", 1)[0] + "…"
    at = min(starts)
    a = max(0, at - width // 3)
    b = min(len(t), a + width)
    a = max(0, b - width)
    piece = t[a:b]
    if a > 0:
        piece = piece.split(" ", 1)[1] if " " in piece else piece
    if b < len(t):
        piece = piece.rsplit(" ", 1)[0]
    return ("…" if a > 0 else "") + piece + ("…" if b < len(t) else "")
