import json

import pytest

from most.config import EngineParams
from most.engine.pipeline import Engine, decision_to_json
from most.engine.progress import ProgressState
from most.engine.recommend.base import ThresholdRecommender
from most.engine.types import REASONS, Post
from most.models.client import ModelError
from most.models.fake import FakeEmbedder
from tests.unit.engine_fixtures import LIB, make_snapshot

RSA_TEXT = LIB[1][2][0]


def engine(snap=None, embedder=None, params=EngineParams()):
    return Engine(snap or make_snapshot(), embedder or FakeEmbedder(), ThresholdRecommender(), params)


@pytest.mark.parametrize("text", ["", "   ", "\n\t"])
def test_empty_text_waits_with_no_text(text):
    d = engine().evaluate(Post(text), ProgressState())
    assert (d.action, d.reason) == ("wait", "no_text")


def test_empty_library_waits_with_no_library():
    d = engine(snap=make_snapshot(lib=[])).evaluate(Post("rsa"), ProgressState())
    assert (d.action, d.reason) == ("wait", "no_library")


def test_model_error_becomes_wait_not_exception():
    class Down(FakeEmbedder):  # the engine asks the model once per screen, through embed_queries
        def embed_query(self, text):
            raise ModelError("embed: timeout")

        def embed_queries(self, texts):
            raise ModelError("embed: timeout")
    d = engine(embedder=Down()).evaluate(Post(RSA_TEXT), ProgressState())
    assert (d.action, d.reason) == ("wait", "model_error")


def test_embedding_dimension_mismatch_becomes_wait_not_exception():
    import numpy as np

    class WrongDimension(FakeEmbedder):
        def embed_queries(self, texts):
            return np.zeros((len(texts), 7), np.float32)

    d = engine(embedder=WrongDimension()).evaluate(Post(RSA_TEXT), ProgressState())
    assert (d.action, d.reason) == ("wait", "model_error")


def test_show_carries_section_chunk_and_ok():
    d = engine().evaluate(Post(RSA_TEXT), ProgressState(current=2))
    assert d.action == "show" and d.reason == "ok"
    assert d.section_id == 2 and d.chunk_id == 200
    assert d.policy == "v0" and d.prob == 1.0


def test_very_long_text_is_truncated():
    d = engine(params=EngineParams(max_query_words=50)).evaluate(Post("primes " * 5000), ProgressState())
    assert len(d.trace.query_text.split()) == 50


def test_wait_reason_is_from_the_list_and_trace_has_rules():
    d = engine().evaluate(Post("my cat loves this pizza honestly"), ProgressState())
    assert d.action == "wait" and d.reason in REASONS
    assert d.trace.rules


def test_decision_json_is_plain_and_finite():
    d = engine().evaluate(Post(RSA_TEXT), ProgressState())
    j = decision_to_json(d)
    s = json.dumps(j, allow_nan=False)  # no NaN / inf leaks
    assert j["action"] == "show" and j["trace"]["top"][0]["section_id"] == 2
    assert "z_min" in j["trace"]["params"] and json.loads(s) == j
