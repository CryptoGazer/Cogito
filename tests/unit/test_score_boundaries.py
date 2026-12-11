"""Every rule's boundary, exactly on it (docs/bugs.md #28: of 15 one-character breaks of the rules, the review's
mutation run found the old tests caught 5). With μ = 0 and σ = 0.5, z = 2·s, so these z are exact."""
import dataclasses

import pytest

from most.config import EngineParams
from most.engine.retrieve import retrieve
from most.engine.types import Post, TermHit
from most.models.fake import FakeEmbedder
from tests.unit.engine_fixtures import make_snapshot
from tests.unit.test_score import ONES, P, RSA, run, snap

SID = RSA + 1


def test_peak_exactly_delta_passes():  # M02: z − median ≥ δ, not >
    res = run([0.5, 1.25, 0.5, 0.5, 0.5, 0.5])  # z: 1, 2.5, 1, 1, 1, 1 → peak 1.5 = δ, z 2.5 = z_min
    assert (res.reason, res.peak) == ("ok", pytest.approx(1.5))
    assert res.scores[0].section_id == SID and res.scores[0].route == "embed"


def test_term_weight_exactly_strong_term_passes():  # M03: weight ≥ strong_term, not >
    hits = [TermHit("rsa", SID, P.strong_term, 0, 3)]
    res = run([0.0, 1.0, 0.0, 0.0, 0.0, 0.0], hits=hits)  # z 2: below z_min, above z_min_term
    assert res.reason == "ok" and res.scores[0].route == "term"
    assert run([0.0, 1.0, 0.0, 0.0, 0.0, 0.0], hits=[TermHit("rsa", SID, 0.59, 0, 3)]).reason == "weak_term_only"


def test_z_exactly_z_min_term_passes_by_term():  # M04: z ≥ z_min_term, not >
    hits = [TermHit("rsa", SID, 0.9, 0, 3)]
    res = run([0.0, 0.75, 0.0, 0.0, 0.0, 0.0], hits=hits)  # z 1.5 = z_min_term
    assert res.reason == "ok" and res.scores[0].route == "term" and res.scores[0].e == pytest.approx(1.0)
    assert run([0.0, 0.74, 0.0, 0.0, 0.0, 0.0], hits=hits).scores[0].e == 0


def test_exactly_short_words_is_not_short():  # M05: short is n_words < short_words
    s = [0.0, 1.5, 0.0, 0.0, 0.0, 0.0]  # z 3: passes at threshold 2.5, not at 3.5
    assert run(s, n_words=P.short_words).reason == "ok"
    assert run(s, n_words=P.short_words - 1).reason == "short_text"


def test_exactly_small_library_sections_is_not_small():  # M06: small is n_open < small_library
    five = run([0.5, 1.25, 0.5, 0.5, 0.5], sn=snap(5))  # peak rule on, threshold 2.5 → passes
    assert five.reason == "ok" and five.rules[1].detail.startswith("best z")
    four = run([0.5, 1.25, 0.5, 0.5], sn=snap(4))  # small: threshold 3.5, no peak rule
    assert four.reason == "below_background" and four.rules[1].detail.startswith("skipped")


def test_embed_route_wins_when_its_evidence_is_larger():  # M08, M09: the larger of the two routes
    params = dataclasses.replace(P, z_min_term=3.0)  # term threshold above the embed one
    hits = [TermHit("rsa", SID, 0.9, 0, 3)]
    top = run([0.0, 2.5, 0.0, 0.0, 0.0, 0.0], hits=hits, params=params).scores[0]  # z 5
    assert top.route == "embed" and top.e == pytest.approx(1 + 5 - 2.5)  # term would give 1 + 5 − 3 = 3


def test_term_route_wins_when_its_evidence_is_larger():  # M09: max of the routes when both pass
    top = run([0.0, 2.5, 0.0, 0.0, 0.0, 0.0], hits=[TermHit("rsa", SID, 0.9, 0, 3)]).scores[0]  # z 5
    assert top.route == "term" and top.e == pytest.approx(1 + 5 - P.z_min_term)  # embed would give 3.5


def test_a_tie_between_routes_goes_to_term():
    params = dataclasses.replace(P, z_min_term=P.z_min)
    top = run([0.0, 2.5, 0.0, 0.0, 0.0, 0.0], hits=[TermHit("rsa", SID, 0.9, 0, 3)], params=params).scores[0]
    assert top.route == "term" and top.e == pytest.approx(3.5)


def test_history_from_the_future_counts_as_now():  # M11: Δt = max(0, now − t)
    params = dataclasses.replace(P, lam=0.5)
    res = run([0.0] * 6, params=params, history=[(160.0, {SID: 2.0})], now=100.0)
    top = res.scores[0]
    assert top.section_id == SID and top.route == "history" and top.e == pytest.approx(0.5 * 2.0)


def test_formulas_are_not_counted_as_content_words():  # M13: a long formula does not dodge short_text
    r = retrieve(Post("rsa keys", formulas=("alpha beta gamma delta epsilon zeta eta theta",)),
                 make_snapshot(), FakeEmbedder(), EngineParams())
    assert r.n_words == 2


def test_weights_scale_evidence_exactly():
    w = list(ONES)
    w[RSA] = 0.5
    assert run([0.5, 1.25, 0.5, 0.5, 0.5, 0.5], w=w).scores[0].e == pytest.approx(0.5 * 1.0)
