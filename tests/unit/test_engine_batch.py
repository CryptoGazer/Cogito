"""Batch engine: a screen of several posts is scored with one embedding request and matrices
(docs/3-architecture.md, section 4, «Несколько постов на экране»)."""
import json
import random

import numpy as np
import pytest

from most.config import EngineParams
from most.engine.pipeline import Engine, screen_to_json
from most.engine.progress import ProgressState
from most.engine.recommend.base import ThresholdRecommender
from most.engine.retrieve import retrieve, retrieve_batch
from most.engine.score import score, score_batch
from most.engine.progress import active_weights
from most.engine.types import Post
from most.models.client import ModelError
from most.models.fake import FakeEmbedder
from tests.unit.engine_fixtures import LIB, make_snapshot
from tests.unit.engine_golden import PATH, answer, compact, inputs, snapshot_for

GOLDEN = json.loads(PATH.read_text(encoding="utf-8"))

RSA = LIB[1][2][1]          # "the private key must stay secret ..."
FOURIER = LIB[3][2][0]
NOISE = ["pizza night with friends", "beach game movie today", "honestly what a vibe",
         "my cat ignores me again", "new music video out now"]


class Counting(FakeEmbedder):
    def __init__(self):
        super().__init__()
        self.calls = []

    def embed_query(self, text):
        self.calls.append(("one", 1))
        return super().embed_query(text)

    def embed_queries(self, texts):
        self.calls.append(("many", len(texts)))
        return super().embed_queries(texts)


def engine(embedder=None, params=EngineParams(), snap=None):
    return Engine(snap or make_snapshot(), embedder or FakeEmbedder(), ThresholdRecommender(), params)


@pytest.mark.parametrize("i", range(len(GOLDEN)))
def test_one_post_answers_match_golden(i):
    assert answer(GOLDEN[i]["case"]) == GOLDEN[i]["answer"]


@pytest.mark.parametrize("start", range(0, 160, 16))
def test_every_item_of_a_screen_gets_the_same_answer_as_alone(start):
    # Golden cases come in groups of 4 that share a library only when k % 4 == 0: take those.
    group = [g["case"] for g in GOLDEN[start:start + 16] if g["case"]["lib"] == GOLDEN[start]["case"]["lib"]]
    base = group[0]
    posts = [inputs(c)[0] for c in group]
    _, state, params, history = inputs(base)
    eng = Engine(snapshot_for(base), FakeEmbedder(), ThresholdRecommender(), params)
    screen = eng.evaluate_screen(posts, state, history=history, now=100.0)
    alone = [compact(eng.evaluate(p, state, history=history, now=100.0)) for p in posts]
    assert [compact(d) for d in screen.items] == alone


def test_screen_of_twelve_posts_makes_one_embedding_request():
    emb = Counting()
    posts = [Post(t) for t in (NOISE * 3)[:11]] + [Post(RSA)]
    engine(embedder=emb).evaluate_screen(posts, ProgressState())
    assert emb.calls == [("many", 12)]


def test_empty_posts_are_not_sent_to_the_model():
    emb = Counting()
    s = engine(embedder=emb).evaluate_screen([Post(""), Post(RSA), Post("   ")], ProgressState())
    assert emb.calls == [("many", 1)]
    assert [d.reason for d in s.items][0] == "no_text" and s.items[2].reason == "no_text"


def test_strongest_item_wins_and_its_decision_is_the_screen_decision():
    posts = [Post(t) for t in NOISE[:3]] + [Post(RSA)] + [Post(t) for t in NOISE[3:]]
    s = engine().evaluate_screen(posts, ProgressState())
    assert s.item == 3
    assert s.decision == s.items[3]
    assert (s.decision.action, s.decision.section_id) == ("show", 2)


def test_two_hooks_on_screen_pick_the_larger_evidence():
    posts = [Post(FOURIER), Post(RSA)]
    s = engine().evaluate_screen(posts, ProgressState())
    shows = [i for i, d in enumerate(s.items) if d.action == "show"]
    assert shows == [0, 1]
    e = [d.trace.top[0].e for d in s.items]
    assert s.item == int(np.argmax(e))


def test_trace_starts_with_the_section_chosen_by_the_recommender():
    from most.engine.recommend.base import Choice

    class RunnerUp:
        name = "runner-up"

        def decide(self, scores, ctx):
            return Choice("show", 1, 1.0)

    eng = Engine(make_snapshot(), FakeEmbedder(), RunnerUp(), EngineParams())
    d = eng.evaluate(Post(RSA), ProgressState())
    assert d.trace.top[0].section_id == d.section_id
    assert len({s.section_id for s in d.trace.top}) == len(d.trace.top)


def test_permuting_items_keeps_the_chosen_post():
    posts = [Post(t) for t in NOISE] + [Post(RSA), Post(FOURIER)]
    eng = engine()
    first = eng.evaluate_screen(posts, ProgressState())
    rnd = random.Random(7)
    for _ in range(5):
        perm = posts[:]
        rnd.shuffle(perm)
        s = eng.evaluate_screen(perm, ProgressState())
        assert perm[s.item] == posts[first.item]
        assert s.decision == first.decision


def test_screen_with_no_hook_waits_on_the_item_closest_to_passing():
    s = engine().evaluate_screen([Post(t) for t in NOISE], ProgressState())
    assert s.decision.action == "wait" and s.item is not None
    assert s.decision == s.items[s.item]


def test_empty_screen_and_screen_of_empty_posts_wait_with_no_text():
    for posts in ([], [Post(""), Post(" ")]):
        s = engine().evaluate_screen(posts, ProgressState())
        assert (s.decision.action, s.decision.reason, s.item) == ("wait", "no_text", None)
        assert len(s.items) == len(posts)


def test_model_error_waits_for_the_whole_screen():
    class Down(FakeEmbedder):
        def embed_queries(self, texts):
            raise ModelError("embed: timeout")
    s = engine(embedder=Down()).evaluate_screen([Post(RSA), Post(FOURIER), Post("")], ProgressState())
    assert (s.decision.action, s.decision.reason) == ("wait", "model_error")
    assert [d.reason for d in s.items] == ["model_error", "model_error", "no_text"]


def test_retrieve_batch_rows_equal_retrieve_one_by_one():
    snap = make_snapshot()
    posts = [Post(t) for t in [RSA, FOURIER, *NOISE]]
    rows = retrieve_batch(posts, snap, FakeEmbedder(), EngineParams())
    for p, r in zip(posts, rows):
        one = retrieve(p, snap, FakeEmbedder(), EngineParams())
        assert np.array_equal(r.s, one.s) and np.array_equal(r.best_chunk, one.best_chunk)
        assert (r.query_text, r.term_hits, r.n_words) == (one.query_text, one.term_hits, one.n_words)


def test_score_batch_rows_equal_score_one_by_one():
    snap = make_snapshot()
    params = EngineParams(lam=0.5)
    posts = [Post(t) for t in [RSA, FOURIER, *NOISE]]
    rs = retrieve_batch(posts, snap, FakeEmbedder(), params)
    w = active_weights(snap, ProgressState(), params)
    hist = [(90.0, {2: 1.5}), (50.0, {4: 0.7})]
    batch = score_batch(rs, w, snap, params, hist, 100.0)
    assert batch == [score(r, w, snap, params, hist, 100.0) for r in rs]


def test_screen_json_is_plain_and_names_the_item():
    s = engine().evaluate_screen([Post(t) for t in NOISE[:2]] + [Post(RSA)], ProgressState())
    j = screen_to_json(s)
    json.dumps(j, allow_nan=False)
    assert j["item"] == 2 and len(j["items"]) == 3 and j["decision"]["action"] == "show"


# ---------- #26: a grid of many cards gives many chances of a false show ----------

def test_grid_bonus_raises_the_threshold_with_the_number_of_items():
    import math
    posts = [Post(RSA)] + [Post(f"cat video number {i}") for i in range(11)]  # a YouTube grid of 12
    base = engine().evaluate_screen(posts, ProgressState())
    raised = engine(params=EngineParams(grid_bonus=0.5)).evaluate_screen(posts, ProgressState())
    z_eff = lambda d: float(next(r.detail for r in d.trace.rules if r.name == "background").split("threshold ")[1])  # noqa: E731
    assert z_eff(raised.items[0]) == pytest.approx(z_eff(base.items[0]) + 0.5 * math.log(12), abs=0.01)
    one = engine(params=EngineParams(grid_bonus=0.5)).evaluate_screen([Post(RSA)], ProgressState())
    assert z_eff(one.items[0]) == pytest.approx(z_eff(base.items[0]), abs=0.01)  # one post: log 1 = 0


def test_grid_bonus_is_off_by_default():
    assert EngineParams().grid_bonus == 0.0
