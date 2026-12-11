import dataclasses

import numpy as np
import pytest

from most.config import EngineParams
from most.engine.retrieve import Retrieval
from most.engine.score import score
from most.engine.types import TermHit
from tests.unit.engine_fixtures import LIB, make_snapshot

P = EngineParams(z_min=2.5, delta=1.5, strong_term=0.6, z_min_term=1.5, short_words=8, short_bonus=1.0,
                 small_library=5, lam=0.0, tau_s=180.0)
ONES = np.ones(6, dtype=np.float32)
RSA, FOURIER, TRIG = 1, 3, 4  # indices; ids are index + 1


def snap(n=6, closed=()):
    s = make_snapshot(LIB[:n], closed=closed)
    return dataclasses.replace(s, mu=np.zeros(n, np.float32), sigma=np.full(n, 0.5, np.float32))


def ret(s, hits=(), n_words=12):
    s = np.asarray(s, dtype=np.float32)
    return Retrieval("q", s, np.zeros(len(s), np.int64), tuple(hits), n_words)


def run(s, w=ONES, hits=(), n_words=12, params=P, sn=None, **kw):
    sn = sn or snap(len(s))
    return score(ret(s, hits, n_words), np.asarray(w, np.float32)[:len(s)], sn, params, **kw)


def test_clear_topic_passes_by_embedding():
    res = run([0.5, 2.5, 0.5, 0.5, 0.5, 0.5])  # z = 1,5,1,1,1,1
    top = res.scores[0]
    assert res.reason == "ok" and top.section_id == RSA + 1 and top.route == "embed"
    assert top.z == pytest.approx(5.0) and top.e == pytest.approx(1 + 5 - 2.5)
    assert res.median_z == pytest.approx(1.0) and res.peak == pytest.approx(4.0)


def test_below_background():
    res = run([1.0, 1.2, 1.0, 1.0, 1.0, 1.0])  # z_best 2.4 < 2.5
    assert res.reason == "below_background" and all(s.e == 0 for s in res.scores)


def test_flat_raise_is_no_peak():
    res = run([2.5] * 6)  # every z = 5, median 5, peak 0
    assert res.reason == "no_peak"


def test_short_text_needs_bigger_margin():
    s = [0.0, 1.5, 0.0, 0.0, 0.0, 0.0]  # z_best 3: passes normally, not with +1 for short text
    assert run(s, n_words=12).reason == "ok"
    assert run(s, n_words=3).reason == "short_text"


def test_weak_term_alone_never_shows():
    hits = [TermHit("cosine", FOURIER + 1, 0.3, 0, 6), TermHit("cosine", TRIG + 1, 0.3, 0, 6)]
    res = run([0.5] * 6, hits=hits)
    assert res.reason == "weak_term_only"


def test_strong_term_passes_with_lower_z():
    hits = [TermHit("rsa", RSA + 1, 0.8, 0, 3)]
    s = [0.0, 1.0, 0.0, 0.0, 0.0, 0.0]  # z_rsa 2.0: below z_min 2.5, above z_min_term 1.5
    res = run(s, hits=hits)
    assert res.reason == "ok" and res.scores[0].route == "term"
    assert res.scores[0].e == pytest.approx(1 + 2.0 - 1.5)


def test_strong_term_still_needs_z_min_term():
    hits = [TermHit("rsa", RSA + 1, 0.8, 0, 3)]
    assert run([0.0, 0.5, 0.0, 0.0, 0.0, 0.0], hits=hits).reason != "ok"  # z 1.0 < 1.5


def test_boundary_z_equal_threshold_passes():
    res = run([0.0, 1.25, 0.0, 0.0, 0.0, 0.0])  # z = 2.5 exactly
    assert res.reason == "ok" and res.scores[0].e == pytest.approx(1.0)


def test_active_weight_scales_e_and_breaks_ties():
    s = [0.0, 2.5, 0.0, 0.0, 2.5, 0.0]
    res = run(s, w=[0.1, 0.1, 0.1, 0.1, 1.0, 0.1])
    assert res.scores[0].section_id == TRIG + 1
    assert res.scores[1].e == pytest.approx(0.1 * (1 + 5 - 2.5))


def test_closed_sections_are_excluded():
    sn = snap(closed=("RSA Cryptosystem",))
    res = run([0.0, 2.5, 0.0, 0.0, 0.0, 0.0], sn=sn)
    assert all(s.section_id != RSA + 1 for s in res.scores)
    assert res.reason != "ok"


def test_all_closed():
    sn = snap(closed=tuple(t for _, t, _ in LIB))
    assert run([1.0] * 6, sn=sn).reason == "all_closed"


def test_small_library_skips_peak_and_raises_threshold():
    sn = snap(3)
    flat = run([2.0, 2.0, 2.0], sn=sn)  # z = 4 everywhere: no peak needed, z_eff = 3.5
    assert flat.reason == "ok"
    assert any(r.name == "peak" and "skipped" in r.detail for r in flat.rules)
    low = run([1.6, 1.6, 1.6], sn=sn)  # z = 3.2 < 3.5
    assert low.reason == "below_background"


def test_history_ignored_when_lambda_zero():
    s = [0.0, 1.0, 0.0, 0.0, 0.0, 0.0]
    hist = [(0.0, {RSA + 1: 5.0})]
    assert run(s, history=hist, now=10.0).reason == run(s).reason == "below_background"


def test_history_helps_when_lambda_positive_and_fades_with_time():
    s = [0.0, 1.0, 0.0, 0.0, 0.0, 0.0]
    p = dataclasses.replace(P, lam=0.5)
    fresh = run(s, params=p, history=[(100.0, {RSA + 1: 2.0})], now=110.0)
    old = run(s, params=p, history=[(0.0, {RSA + 1: 2.0})], now=1000.0)
    assert fresh.reason == "ok" and fresh.scores[0].route == "history"
    assert old.scores[0].e < fresh.scores[0].e


def test_sections_without_chunks_are_skipped():
    res = run([0.0, 2.5, -np.inf, 0.0, 0.0, 0.0])
    assert all(s.section_id != 3 for s in res.scores)
    assert res.reason == "ok"


def test_rules_explain_every_decision():
    res = run([1.0, 1.2, 1.0, 1.0, 1.0, 1.0])
    names = {r.name for r in res.rules}
    assert {"background", "peak", "short_text", "strong_term"} <= names
    assert not next(r for r in res.rules if r.name == "background").passed
