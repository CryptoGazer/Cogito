import numpy as np
import pytest

from most.config import load_config
from most.engine.snapshot import load_snapshot
from most.eval.retrieval import load_retrieval_set, run_retrieval
from most.library.ingest import ingest_pdf
from most.library.search import search_chunks
from most.models.client import ModelClient
from most.store.db import open_db
from most.store.index import VectorIndex
from tests.unit import pdf_factory


@pytest.fixture(scope="module")
def qwen():
    return ModelClient(load_config(profile="mac-m2-qwen-embed").profile)  # comparison profile since 2026-12-10


@pytest.mark.model
def test_qwen_server_returns_normalized_2560_vectors(qwen):
    status = qwen.check()["embed"]
    assert status.ok, status.detail
    docs = qwen.embed_docs(
        ["RSA depends on factoring a modulus made from large primes.",
         "Fourier analysis represents a periodic wave with sine and cosine harmonics."],
        ["Public-Key Cryptography", "Fourier Series"],
        subjects=["Cybersecurity", "Signals"], materials=["Crypto", "DSP"],
    )
    query = qwen.embed_query("How could quantum factoring break public-key encryption?")
    assert docs.shape == (2, 2560) and query.shape == (2560,)
    assert np.allclose(np.linalg.norm(docs, axis=1), 1.0, atol=1e-5)
    assert np.isclose(np.linalg.norm(query), 1.0, atol=1e-5)
    assert query @ docs[0] > query @ docs[1]


@pytest.mark.model
def test_qwen_retrieval_golden_set(qwen):
    documents, cases = load_retrieval_set("tests/golden/library/cases.toml")
    report = run_retrieval(documents, cases, qwen)
    assert report.recall1 >= 0.80
    assert report.recall3 >= 0.93
    assert report.by_tag["cross_language"] >= 0.80


@pytest.mark.model
def test_qwen_ingest_index_and_semantic_search_end_to_end(qwen, tmp_path):
    db = open_db(tmp_path / "most.db")
    index = VectorIndex(tmp_path, qwen.model_id, qwen.dimensions)
    ingest_pdf(pdf_factory.retrieval_corpus(tmp_path / "retrieval.pdf"), "Study", db, qwen, index)
    snapshot = load_snapshot(db, index)
    hits = search_chunks("A quantum factoring machine makes old encrypted messages readable", snapshot, qwen, k=3)
    titles = [snapshot.titles[snapshot.chunk_section_idx[h.index]] for h in hits]
    assert "Public-Key Cryptography" in titles
