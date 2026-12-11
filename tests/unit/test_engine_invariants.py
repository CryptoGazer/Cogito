"""Properties the engine must keep on any library and any post (docs/4-dev-plan.md, T2.7)."""
import dataclasses
import zlib

import numpy as np

from hypothesis import HealthCheck, given, settings, strategies as st

from most.config import EngineParams
from most.engine.pipeline import Engine
from most.engine.progress import ProgressState
from most.engine.recommend.base import ThresholdRecommender
from most.engine.types import REASONS, Post
from most.models.fake import FakeEmbedder
from tests.unit.engine_fixtures import make_snapshot

VOCAB = ("rsa prime modulus key private public cipher fourier cosine sine wave signal frequency "
         "matrix vector eigenvalue graph node edge tree proof lemma theorem integral derivative limit "
         "cat pizza music beach game movie love today honestly vibe").split()
words = st.lists(st.sampled_from(VOCAB), min_size=3, max_size=14).map(" ".join)
chunk_lists = st.lists(words, min_size=1, max_size=3)


@st.composite
def cases(draw):
    """(library, closed titles, post text). A shared chunk pool gives exact ties between sections;
    posts built from part of a chunk's words give similarities near the thresholds."""
    pool = draw(st.lists(words, min_size=2, max_size=4))
    chunk = st.one_of(st.sampled_from(pool), words)
    n = draw(st.integers(1, 8))
    lib = [(draw(st.integers(1, 2)), f"Section {i} " + draw(st.sampled_from(VOCAB)),
            draw(st.lists(chunk, min_size=1, max_size=3))) for i in range(n)]
    closed = tuple(t for _, t, _ in lib if draw(st.integers(0, 3)) == 0)
    src = draw(st.sampled_from(pool)).split()
    kind = draw(st.sampled_from(["exact", "partial", "partial", "words", "unicode"]))
    if kind == "exact":
        text = " ".join(src)
    elif kind == "partial":
        keep = draw(st.lists(st.sampled_from(src), min_size=1, max_size=len(src)))
        text = " ".join(keep + draw(st.lists(st.sampled_from(VOCAB), max_size=6)))
    elif kind == "words":
        text = draw(words)
    else:
        text = draw(st.text(max_size=300))
    return lib, closed, text


SETTINGS = settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])


def run(lib, closed, text, params=EngineParams(), picked=frozenset(), ids=None, history=()):
    snap = make_snapshot(lib, closed=closed, ids=ids)
    # The fake embedder's background is almost zero, so z is either ~0 or huge and thresholds never
    # bind. A per-case background spread (deterministic, from the text) puts z in the working range.
    spread = 0.02 + (zlib.crc32(text.encode("utf-8", "surrogatepass")) % 20) / 100
    snap = dataclasses.replace(snap, sigma=np.maximum(snap.sigma, spread).astype(np.float32))
    eng = Engine(snap, FakeEmbedder(), ThresholdRecommender(), params)
    return eng.evaluate(Post(text), ProgressState(picked=picked), history=history, now=100.0), snap


@SETTINGS
@given(cases())
def test_show_points_to_open_known_section(case):
    lib, closed, text = case
    d, snap = run(lib, closed, text)
    if d.action == "show":
        titles = dict(zip(snap.section_ids.tolist(), snap.titles))
        assert d.section_id in titles and titles[d.section_id] not in closed


@SETTINGS
@given(cases())
def test_show_has_positive_evidence_and_a_route(case):
    d, _ = run(*case)
    if d.action == "show":
        top = d.trace.top[0]
        assert d.reason == "ok" and top.e > 0 and top.route in ("embed", "term", "history")
        assert top.section_id == d.section_id


@SETTINGS
@given(cases())
def test_same_input_same_output(case):
    a, _ = run(*case)
    b, _ = run(*case)
    assert a == b


@SETTINGS
@given(cases(), st.floats(0.0, 3.0))
def test_raising_z_min_never_turns_wait_into_show(case, bump):
    p = EngineParams()
    low, _ = run(*case, params=p)
    high, _ = run(*case, params=dataclasses.replace(p, z_min=p.z_min + bump))
    if low.action == "wait":
        assert high.action == "wait"


@SETTINGS
@given(cases(), st.randoms(use_true_random=False))
def test_permuting_sections_keeps_the_chosen_section(case, rnd):
    lib, closed, text = case
    ids = list(range(10, 10 + len(lib)))
    picked = frozenset(ids[: max(1, len(ids) // 2)])
    a, _ = run(lib, closed, text, picked=picked, ids=ids)
    perm = list(range(len(lib)))
    rnd.shuffle(perm)
    b, _ = run([lib[i] for i in perm], closed, text, picked=picked, ids=[ids[i] for i in perm])
    assert (a.action, a.section_id) == (b.action, b.section_id)


@SETTINGS
@given(cases())
def test_history_is_ignored_when_lambda_is_zero(case):
    a, _ = run(*case)
    b, snap = run(*case, history=[(99.0, {1: 50.0, 2: 50.0})])
    assert (a.action, a.section_id, a.reason) == (b.action, b.section_id, b.reason)


@SETTINGS
@given(cases(), st.text(max_size=2000))
def test_any_unicode_post_is_handled(case, text):
    d, _ = run(case[0], case[1], text)
    assert d.action in ("show", "wait")


@SETTINGS
@given(cases())
def test_every_wait_has_a_known_reason_and_a_failed_or_explaining_rule(case):
    d, _ = run(*case)
    if d.action == "wait":
        assert d.reason in REASONS and d.reason != "ok"
        assert d.trace.rules
        if d.reason == "below_background":
            assert not next(r for r in d.trace.rules if r.name == "background").passed
        if d.reason == "no_peak":
            assert not next(r for r in d.trace.rules if r.name == "peak").passed
        if d.reason == "short_text":
            assert not next(r for r in d.trace.rules if r.name == "short_text").passed
