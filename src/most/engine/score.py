"""Scoring: is this post a real hook for something the person studies now?
(docs/3-architecture.md, section 4: "Защита от одного слова", "Добавка от предыдущих постов").

A section passes by one of two routes:
  embed — z ≥ z_eff and the section stands out over the median z by δ (the peak rule);
  term  — a specific dictionary term (weight ≥ strong_term) hit it and z ≥ z_min_term.
z is the similarity in units of the section's own background: z = (s − μ) / σ.
z_eff = z_min, +short_bonus for a short post, +1 (and no peak rule) for a tiny library,
+grid_bonus · ln(items on the screen) - a grid of 12 cards is 12 chances of a false show (#26; 0 by default).
Evidence of a passing section: e = w · (1 + z − threshold of its route); failing: 0.
Previous posts add λ · Σ e_prev · exp(−Δt / τ); λ = 0 until calibrated.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

import numpy as np

from most.config import EngineParams
from most.engine.retrieve import Retrieval
from most.engine.snapshot import LibrarySnapshot
from most.engine.types import RuleResult, SectionScore

History = Sequence[tuple[float, dict[int, float]]]  # (timestamp, {section_id: e})


@dataclass(frozen=True)
class ScoreResult:
    scores: list[SectionScore]  # open sections with chunks, best first
    rules: list[RuleResult]
    median_z: float
    peak: float
    reason: str
    z_best: float = -math.inf   # best z over open sections
    z_eff: float = math.inf     # embed threshold for this post; z_best − z_eff says how close it came


def _history_vector(history: History, snap: LibrarySnapshot, now: float, params: EngineParams) -> np.ndarray:
    """λ · Σ e_prev · exp(−Δt / τ) per section, summed in history order (as the one-post engine did)."""
    out = np.zeros(snap.n, dtype=np.float64)
    if params.lam <= 0 or not history:
        return out
    for i, sid in enumerate(snap.section_ids):
        out[i] = sum(e.get(int(sid), 0.0) * math.exp(-max(0.0, now - t) / params.tau_s) for t, e in history)
    return params.lam * out


def score(r: Retrieval, w: np.ndarray, snap: LibrarySnapshot, params: EngineParams,
          history: History = (), now: float = 0.0) -> ScoreResult:
    return score_batch([r], w, snap, params, history, now)[0]


def score_batch(rs: Sequence[Retrieval], w: np.ndarray, snap: LibrarySnapshot, params: EngineParams,
                history: History = (), now: float = 0.0, screen_items: int = 1) -> list[ScoreResult]:
    """Score every post of a screen at once: z, both routes and the evidence are (posts × sections) matrices.
    Only the per-post trace (sorted section list, rules, reason) is built in Python."""
    if not rs:
        return []
    if snap.n == 0:
        return [ScoreResult([], [RuleResult("library", False, "library is empty")], 0.0, 0.0, "no_library")
                for _ in rs]
    S = np.stack([r.s for r in rs]).astype(np.float64)                  # (P, N)
    valid = np.isfinite(S) & ~snap.closed[None, :]                       # (P, N)
    any_valid = valid.any(axis=1)

    Z = np.full(S.shape, -np.inf, dtype=np.float64)
    Z[valid] = ((S - snap.mu[None, :]) / snap.sigma[None, :])[valid]
    Zv = np.where(valid, Z, -np.inf)
    best = np.argmax(Zv, axis=1)                                         # (P,)
    z_best = Zv[np.arange(len(rs)), best]
    n_open = valid.sum(axis=1)
    small = n_open < params.small_library
    short = np.array([r.n_words < params.short_words for r in rs])
    z_eff = (params.z_min + np.where(short, params.short_bonus, 0.0) + np.where(small, 1.0, 0.0)
             + params.grid_bonus * math.log(max(1, screen_items)))

    sec_pos = {int(sid): i for i, sid in enumerate(snap.section_ids)}
    strong = np.zeros(S.shape, dtype=np.float64)                         # best term weight per (post, section)
    for p, r in enumerate(rs):
        for h in r.term_hits:
            i = sec_pos.get(h.section_id)
            if i is not None:
                strong[p, i] = max(strong[p, i], h.weight)

    median_z = np.zeros(len(rs))
    for p in np.flatnonzero(any_valid):
        median_z[p] = float(np.median(Z[p, valid[p]]))
    peak = z_best - median_z

    embed_ok = valid & (Z >= z_eff[:, None]) & (small[:, None] | (Z - median_z[:, None] >= params.delta))
    term_ok = valid & (strong >= params.strong_term) & (Z >= params.z_min_term)
    with np.errstate(invalid="ignore"):
        embed_v = np.where(embed_ok, 1.0 + Z - z_eff[:, None], -np.inf)
        term_v = np.where(term_ok, 1.0 + Z - params.z_min_term, -np.inf)
    use_term = term_ok & (term_v >= embed_v)                             # a tie goes to "term", as max() did
    base = np.where(use_term, term_v, np.where(embed_ok, embed_v, 0.0))
    hist = _history_vector(history, snap, now, params)                   # (N,)
    E = w.astype(np.float64)[None, :] * base + hist[None, :]

    out: list[ScoreResult] = []
    for p, r in enumerate(rs):
        if not any_valid[p]:
            out.append(ScoreResult([], [RuleResult("library", False, "every section is closed or has no text")],
                                   0.0, 0.0, "all_closed"))
            continue
        out.append(_explain(p, r, snap, params, history, w, S, Z, E, valid, use_term, embed_ok, hist,
                            float(median_z[p]), float(peak[p]), int(best[p]), float(z_best[p]), float(z_eff[p]),
                            bool(small[p]), bool(short[p]), int(n_open[p])))
    return out


def _explain(p, r, snap, params, history, w, S, Z, E, valid, use_term, embed_ok, hist,
             median_z, peak, best, z_best, z_eff, small, short, n_open) -> ScoreResult:
    idx = np.flatnonzero(valid[p])
    scores: list[SectionScore] = []
    for i in idx:
        route = "term" if use_term[p, i] else "embed" if embed_ok[p, i] else "none"
        if route == "none" and hist[i] > 0:
            route = "history"
        ci = int(r.best_chunk[i])
        scores.append(SectionScore(
            section_id=int(snap.section_ids[i]), title=snap.titles[i], s=float(r.s[i]), z=float(Z[p, i]),
            w=float(w[i]), e=float(E[p, i]),
            best_chunk_id=int(snap.chunk_ids[ci]) if ci >= 0 else -1,
            page=int(snap.chunk_pages[ci]) if ci >= 0 else -1, route=route))
    scores.sort(key=lambda x: (-x.e, -x.w, x.section_id))

    strong_terms = sorted({(h.term, round(h.weight, 2)) for h in r.term_hits if h.weight >= params.strong_term})
    weak_terms = sorted({(h.term, round(h.weight, 2)) for h in r.term_hits if h.weight < params.strong_term})
    rules = [
        RuleResult("background", z_best >= z_eff,
                   f"best z {z_best:.2f} ({snap.titles[best]}) vs threshold {z_eff:.2f}"),
        RuleResult("peak", True, f"skipped: library of {n_open} open sections (< {params.small_library})")
        if small else RuleResult("peak", peak >= params.delta, f"best z − median z = {peak:.2f} vs δ {params.delta:.2f}"),
        RuleResult("short_text", not short,
                   f"{r.n_words} content words" + (f" (< {params.short_words}: threshold +{params.short_bonus})" if short else "")),
        RuleResult("strong_term", bool(strong_terms),
                   "strong: " + (", ".join(f"{t} {w}" for t, w in strong_terms) or "none")
                   + ("; weak: " + ", ".join(f"{t} {w}" for t, w in weak_terms) if weak_terms else "")),
    ]
    if params.lam > 0:
        rules.append(RuleResult("history", True, f"λ = {params.lam}, τ = {params.tau_s:.0f} s, {len(history)} previous posts"))

    if scores and scores[0].e > 0:
        reason = "ok"
    elif r.term_hits and not strong_terms:
        reason = "weak_term_only"
    elif short and z_best >= z_eff - params.short_bonus:
        reason = "short_text"
    elif z_best < z_eff:
        reason = "below_background"
    else:
        reason = "no_peak"
    return ScoreResult(scores, rules, median_z, peak, reason, z_best, z_eff)
