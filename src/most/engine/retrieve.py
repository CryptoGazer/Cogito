"""Stage 1 (dictionary) and stage 2 (embedding) of the search (docs/3-architecture.md, section 4)."""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass

import numpy as np

from most.config import EngineParams
from most.engine.snapshot import LibrarySnapshot
from most.engine.types import Post, TermHit
from most.library.background import section_max
from most.models.client import Embedder, ModelError
from most.words import STOP, words


def content_words(text: str) -> list[str]:
    """Words that carry meaning: any alphabet, without English, German and Russian function words (most.words)."""
    return [w for w in words(text) if w not in STOP and len(w) > 1]


@dataclass(frozen=True)
class Retrieval:
    query_text: str
    s: np.ndarray            # (S,) best cosine per section, -inf if it has no chunks
    best_chunk: np.ndarray   # (S,) chunk index of that best cosine, -1 if none
    term_hits: tuple[TermHit, ...]
    n_words: int


CHARS_PER_WORD = 8  # a post without spaces is cut too: at most max_words × 8 characters go to the model


def query_parts(post: Post, max_words: int) -> tuple[str, int]:
    """The text that is embedded — topic, text, formulas; whitespace collapsed; first `max_words` words, at most
    max_words × CHARS_PER_WORD characters — and where the post itself (text and formulas) starts in it.
    Term hits and content words come from this same text, so a hit's offsets point into it and a term the model
    never saw cannot lead to a section (docs/bugs.md #14-15)."""
    topic = post.topic.split()[:max_words]
    body = (post.text.split() + " ".join(post.formulas).split())[:max_words - len(topic)]
    head = " ".join(topic)
    start = len(head) + 1 if head and body else len(head)
    qt = " ".join(topic + body)[:max_words * CHARS_PER_WORD]
    return qt, min(start, len(qt))


def query_text(post: Post, max_words: int) -> str:
    return query_parts(post, max_words)[0]


def similarities(queries: np.ndarray, chunk_embs: np.ndarray) -> np.ndarray:
    """(P, D) query vectors x (C, D) chunk vectors -> (P, C) cosines (both unit length), float32.
    Each query is its own matrix-vector product, so a post gets the same numbers alone or among others on the screen
    (a float32 matrix-matrix product's last bit depends on how many rows go in at once). Measured 2026-12-10 on
    20 000 chunks x 10 posts: 41 ms, against 199 ms for the float64 product it replaces (that one copied the whole
    chunk matrix to float64 on every call).
    Query vectors of another length than the library's mean the server now runs another model under the same
    name: ModelError, so the engine waits instead of crashing (docs/bugs.md #12)."""
    q = np.asarray(queries, dtype=np.float32)
    e = np.ascontiguousarray(chunk_embs, dtype=np.float32)
    if e.shape[0] and (q.ndim != 2 or q.shape[1] != e.shape[1]):
        raise ModelError(f"embed: query vectors have dimension {q.shape[-1]}, the library index {e.shape[1]} "
                         "(another model on the server? reindex or fix the profile)")
    out = np.empty((q.shape[0], e.shape[0]), dtype=np.float32)
    for i in range(q.shape[0]):
        out[i] = e @ q[i]
    return out


def best_chunks(sims: np.ndarray, s: np.ndarray, chunk_section_idx: np.ndarray) -> np.ndarray:
    """sims (P, C), s (P, S) = section max of sims -> (P, S) index of the chunk giving that max, -1 if none.
    On a tie the chunk with the larger index wins."""
    n_posts, n_sections = s.shape
    best = np.full((n_sections, n_posts), -1, dtype=np.int64)
    if sims.shape[1]:
        is_max = sims == s[:, chunk_section_idx]
        cand = np.where(is_max, np.arange(sims.shape[1], dtype=np.int64)[None, :], -1)
        np.maximum.at(best, chunk_section_idx, cand.T)
    return best.T


def retrieve_batch(posts: list[Post], snap: LibrarySnapshot, embedder: Embedder,
                   params: EngineParams) -> list[Retrieval]:
    """Every post of a screen at once: one embedding request for the posts with text, one matrix product.
    A post without text gets s = -inf everywhere and is never sent to the model."""
    parts = [query_parts(p, params.max_query_words) for p in posts]
    qts = [qt for qt, _ in parts]
    hits = [tuple(dataclasses.replace(h, start=h.start + at, end=h.end + at) for h in snap.dictionary.find(qt[at:]))
            for qt, at in parts]
    n_words = [len(content_words(" ".join(f"{p.topic} {p.text}".split()[:params.max_query_words])[
        :params.max_query_words * CHARS_PER_WORD])) for p in posts]
    n = snap.n
    s = np.full((len(posts), n), -np.inf, dtype=np.float32)
    best = np.full((len(posts), n), -1, dtype=np.int64)
    live = [i for i, q in enumerate(qts) if q.strip()]
    if n and live:
        q = np.asarray(embedder.embed_queries([qts[i] for i in live]), dtype=np.float32)
        if q.ndim != 2 or q.shape[0] != len(live):
            raise ModelError(f"embed: query matrix has invalid shape {q.shape}")
        if len(snap.chunk_embs) and q.shape[1] != snap.chunk_embs.shape[1]:
            raise ModelError(f"embed: query dimension {q.shape[1]} does not match index dimension "
                             f"{snap.chunk_embs.shape[1]}")
        sims = similarities(q, snap.chunk_embs)
        s_live = section_max(sims, snap.chunk_section_idx, n)
        s[live] = s_live
        best[live] = best_chunks(sims, s_live, snap.chunk_section_idx)
    return [Retrieval(qts[i], s[i], best[i], hits[i], n_words[i]) for i in range(len(posts))]


def retrieve(post: Post, snap: LibrarySnapshot, embedder: Embedder, params: EngineParams) -> Retrieval:
    return retrieve_batch([post], snap, embedder, params)[0]
