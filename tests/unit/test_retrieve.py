import numpy as np
import pytest

from most.config import EngineParams
from most.engine.retrieve import content_words, retrieve, similarities
from most.engine.snapshot import load_snapshot
from most.engine.types import Post
from most.library.ingest import ingest_pdf
from most.models.fake import FakeEmbedder
from most.store.db import open_db
from most.store.index import VectorIndex
from tests.unit import pdf_factory as pf
from tests.unit.engine_fixtures import LIB, make_snapshot

P = EngineParams()


def test_section_score_is_max_cosine_over_its_chunks():
    snap, e = make_snapshot(), FakeEmbedder()
    r = retrieve(Post("lost my private key"), snap, e, P)
    q = e.embed_query(r.query_text)
    rsa = snap.titles.index("RSA Cryptosystem")
    cos = snap.chunk_embs[snap.chunk_section_idx == rsa] @ q
    assert r.s[rsa] == pytest.approx(cos.max(), abs=1e-6)
    assert snap.chunk_section_idx[r.best_chunk[rsa]] == rsa
    assert r.best_chunk[rsa] == np.flatnonzero(snap.chunk_section_idx == rsa)[cos.argmax()]


def test_section_without_chunks_is_minus_inf():
    lib = LIB + [(3, "Empty Chapter", [])]
    snap = make_snapshot(lib)
    r = retrieve(Post("anything"), snap, FakeEmbedder(), P)
    assert np.isneginf(r.s[-1]) and r.best_chunk[-1] == -1


def test_query_text_joins_topic_text_and_formulas_and_is_truncated():
    snap = make_snapshot()
    r = retrieve(Post("meme text", topic="Fourier", formulas=("a_n cos(n w t)",)), snap, FakeEmbedder(), P)
    assert r.query_text.startswith("Fourier") and "meme text" in r.query_text and "cos(n w t)" in r.query_text
    long = retrieve(Post("word " * 1000), snap, FakeEmbedder(), EngineParams(max_query_words=50))
    assert len(long.query_text.split()) == 50


def test_term_hits_come_from_text_and_formulas():
    snap = make_snapshot()
    r = retrieve(Post("this rsa meme", formulas=("fourier",)), snap, FakeEmbedder(), P)
    assert {h.term for h in r.term_hits} >= {"rsa", "fourier"}


def test_content_words_skip_stopwords_and_emoji():
    assert content_words("I love the RSA meme 😂 so much") == ["love", "rsa", "meme"]


def test_snapshot_loads_from_ingested_library(tmp_path):
    db, e = open_db(tmp_path / "m.db"), FakeEmbedder()
    idx = VectorIndex(tmp_path, e.model_id)
    ingest_pdf(pf.with_toc(tmp_path / "a.pdf"), "Crypto", db, e, idx)
    db.execute("update section set status = 'done' where title = 'Intro'")
    db.commit()
    snap = load_snapshot(db, idx)
    assert snap.titles == ("Intro", "RSA", "Diffie-Hellman")
    assert snap.closed.tolist() == [True, False, False]
    assert snap.chunk_embs.shape[0] == len(snap.chunk_ids) == len(snap.chunk_pages)
    assert snap.mu.shape == (3,)
    assert "rsa" in snap.dictionary.entries


def test_snapshot_of_empty_library(tmp_path):
    snap = load_snapshot(open_db(tmp_path / "m.db"), VectorIndex(tmp_path, "x"))
    assert len(snap.section_ids) == 0
    r = retrieve(Post("hello"), snap, FakeEmbedder(), P)
    assert r.s.shape == (0,)


def test_similarities_are_each_posts_own_product_in_float32():
    """Each post is multiplied by the chunk matrix on its own (a float32 matrix-vector product): its similarities cannot
    depend on how many posts share the screen, and the chunk matrix is never copied to float64 (5x slower, 2x memory)."""
    rng = np.random.default_rng(1)
    chunks = rng.standard_normal((500, 64)).astype(np.float32)
    posts = rng.standard_normal((7, 64)).astype(np.float32)
    s = similarities(posts, chunks)
    assert s.dtype == np.float32 and s.shape == (7, 500)
    for i in range(7):
        assert np.array_equal(s[i], chunks @ posts[i])
        assert np.array_equal(s[i], similarities(posts[i:i + 1], chunks)[0])
    assert np.allclose(s, posts.astype(np.float64) @ chunks.T.astype(np.float64), atol=1e-4)


def test_similarities_of_an_empty_library():
    assert similarities(np.ones((3, 8), np.float32), np.zeros((0, 8), np.float32)).shape == (3, 0)


def test_content_words_in_german_and_russian():
    assert content_words("Zeitabhängige elektrodynamische Felder und Maßeinheiten") == [
        "zeitabhängige", "elektrodynamische", "felder", "maßeinheiten"]
    assert content_words("это уравнение Максвелла и закон Фарадея") == ["уравнение", "максвелла", "закон", "фарадея"]


def test_german_function_words_that_are_english_words_are_kept():
    assert content_words("war hat die man bin") == ["war", "hat", "die", "man", "bin"]


# ---------- hits point into query_text, and only the part that is embedded (bugs #14-15, review C1) ----------

def _hit_texts(r):
    return [r.query_text[h.start:h.end] for h in r.term_hits]


def test_hit_offsets_point_into_query_text_after_the_topic():
    snap = make_snapshot()
    r = retrieve(Post("so  the   RSA trick", topic="Cryptography"), snap, FakeEmbedder(), P)
    assert r.term_hits and set(_hit_texts(r)) == {"RSA"}


def test_hit_offsets_of_a_formula_only_post():
    r = retrieve(Post("", formulas=("RSA",)), make_snapshot(), FakeEmbedder(), P)
    assert _hit_texts(r) == ["RSA"]


def test_topic_alone_gives_no_term_hits():
    r = retrieve(Post("hello there", topic="RSA"), make_snapshot(), FakeEmbedder(), P)
    assert r.term_hits == ()


def test_terms_past_the_embedded_words_are_not_hits():
    r = retrieve(Post("word " * 300 + "RSA"), make_snapshot(), FakeEmbedder(), EngineParams(max_query_words=200))
    assert r.term_hits == ()


def test_content_words_are_counted_in_the_embedded_words_only():
    many = " ".join(f"{a}{b}x" for a in "bcdfghjklm" for b in "bcdfghjklm")  # 100 distinct content words
    r = retrieve(Post(many), make_snapshot(), FakeEmbedder(), EngineParams(max_query_words=30))
    assert r.n_words == 30


def test_a_huge_word_is_cut_before_the_model():
    r = retrieve(Post("x" * 10_000), make_snapshot(), FakeEmbedder(), EngineParams(max_query_words=200))
    assert 0 < len(r.query_text) <= 200 * 8
