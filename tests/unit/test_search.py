"""Search over the library's fragments for the hub's Search screen (the meaning of a query, not exact words)."""
import numpy as np
import pytest

from most.library.search import search_chunks, snippet
from most.models.client import ModelError
from most.models.fake import FakeEmbedder
from tests.unit.engine_fixtures import LIB, make_snapshot


def test_best_hit_is_the_fragment_about_the_query():
    snap = make_snapshot()
    hits = search_chunks("lose the private key and you cannot decrypt", snap, FakeEmbedder(), k=3)
    assert hits[0].chunk_id == 201          # RSA section, its second chunk
    assert [h.score for h in hits] == sorted([h.score for h in hits], reverse=True)


def test_k_limits_and_scores_are_cosines():
    snap = make_snapshot()
    hits = search_chunks("fourier series cosine waves", snap, FakeEmbedder(), k=2)
    assert len(hits) == 2 and all(-1.0 <= h.score <= 1.0 for h in hits)


def test_filter_by_material():
    snap = make_snapshot()
    hits = search_chunks("key", snap, FakeEmbedder(), k=10, material_ids={2})
    assert hits and all(int(snap.material_ids[snap.chunk_section_idx[h.index]]) == 2 for h in hits)


def test_empty_query_or_library_gives_nothing():
    assert search_chunks("   ", make_snapshot(), FakeEmbedder()) == []
    assert search_chunks("rsa", make_snapshot(lib=[]), FakeEmbedder()) == []


def test_one_embedding_request():
    calls = []

    class Counting(FakeEmbedder):
        def embed_queries(self, texts):
            calls.append(len(texts))
            return super().embed_queries(texts)

    search_chunks("rsa modulus", make_snapshot(), Counting())
    assert calls == [1]


def test_query_and_index_dimension_mismatch_is_model_error():
    class WrongDimension(FakeEmbedder):
        def embed_queries(self, texts):
            return np.zeros((len(texts), 7), np.float32)

    with pytest.raises(ModelError, match="dimension"):
        search_chunks("rsa", make_snapshot(), WrongDimension())


def test_snippet_is_a_window_around_the_first_query_word():
    text = " ".join(f"w{i}" for i in range(100)) + " carnot cycle is ideal " + " ".join(f"v{i}" for i in range(100))
    s = snippet(text, "Carnot efficiency", width=80)
    assert "carnot cycle" in s and s.startswith("…") and s.endswith("…") and len(s) <= 84


def test_snippet_without_a_match_is_the_start():
    assert snippet("short text here", "nothing", width=80) == "short text here"
    long = "a " * 200
    assert snippet(long, "zzz", width=40).endswith("…")
