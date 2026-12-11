"""The library's embedding model since 2026-12-10 (owner): EmbeddingGemma-300M Q8_0 on a live llama-server.

On the Mac (scripts/run-embeddinggemma-mac.sh):  uv run pytest -m model tests/model/test_gemma_embedding.py
On the 4090 through the tunnel, with COGITO_4090_KEY set:
  MOST_GEMMA_PROFILE=remote-4090 uv run pytest -m model tests/model/test_gemma_embedding.py
test_this_server_gives_the_vectors_the_mac_gave says whether that server is started right (no --pooling last, the
whole input in one micro-batch, the same weights)."""
import dataclasses
import json
import os
from pathlib import Path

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


PROFILE = os.environ.get("MOST_GEMMA_PROFILE", "mac-m2-library")
REFERENCE = Path(__file__).parents[1] / "golden" / "gemma_reference.json"


@pytest.fixture(scope="module")
def gemma():
    return ModelClient(load_config(profile=PROFILE).profile)


DOCS = (["RSA depends on factoring a modulus made from large primes.",
         "Fourier analysis represents a periodic wave with sine and cosine harmonics."],
        ["Public-Key Cryptography", "Fourier Series"])


@pytest.mark.model
def test_gemma_server_returns_normalized_768_vectors(gemma):
    status = gemma.check()["embed"]
    assert status.ok, status.detail
    docs = gemma.embed_docs(*DOCS, subjects=["Cybersecurity", "Signals"], materials=["Crypto", "DSP"])
    query = gemma.embed_query("How could quantum factoring break public-key encryption?")
    assert docs.shape == (2, 768) and query.shape == (768,)
    assert np.allclose(np.linalg.norm(docs, axis=1), 1.0, atol=1e-5)
    assert query @ docs[0] > query @ docs[1]


@pytest.mark.model
def test_a_german_section_answers_an_english_and_a_russian_post(gemma):
    docs = gemma.embed_docs(
        ["Ein Deadlock entsteht, wenn Prozesse zyklisch aufeinander warten und keiner seine Betriebsmittel freigibt.",
         "Die Fourier-Reihe stellt ein periodisches Signal als Summe von Sinus- und Kosinusschwingungen dar."],
        ["Deadlocks", "Fourier-Reihen"], subjects=["Betriebssysteme", "Signale"], materials=["Skript", "Skript"])
    posts = gemma.embed_queries(["my two threads froze, each waiting for the other's lock",
                                 "два потока зависли, каждый ждёт блокировку другого"])
    assert (posts @ docs[0] > posts @ docs[1]).all()


@pytest.mark.model
def test_this_server_gives_the_vectors_the_mac_gave(gemma):
    ref = json.loads(REFERENCE.read_text(encoding="utf-8"))
    role = gemma.profile.roles["embed"]
    assert (role.model, role.doc_prefix, role.query_prefix) == (ref["model"], ref["doc_prefix"], ref["query_prefix"])
    d = ref["docs"]
    got = [*gemma.embed_docs(d["texts"], d["titles"], subjects=d["subjects"], materials=d["materials"]),
           gemma.embed_query(ref["query"])]
    cos = [round(float(v @ np.asarray(w, dtype=np.float32)), 4) for v, w in zip(got, ref["vectors"])]
    # Metal and CUDA differ in the 4th decimal at most; --pooling last or a split input gives far less
    assert min(cos) > 0.995, f"cosines with the Mac's vectors: {cos}"


@pytest.mark.model
def test_shorter_vectors_are_the_start_of_the_full_ones(gemma):
    full = gemma
    role = dataclasses.replace(full.profile.roles["embed"], truncate=256)  # as mac-m2-gemma-256 does
    short = ModelClient(dataclasses.replace(full.profile, roles={**full.profile.roles, "embed": role}))
    a, b = full.embed_docs(*DOCS), short.embed_docs(*DOCS)
    assert b.shape == (2, 256)
    start = a[:, :256] / np.linalg.norm(a[:, :256], axis=1, keepdims=True)
    assert (np.sum(start * b, axis=1) > 0.999).all()  # the server's batching moves the 4th decimal
    assert short.model_id != full.model_id


@pytest.mark.model
def test_gemma_retrieval_golden_set(gemma):
    documents, cases = load_retrieval_set("tests/golden/library/cases.toml")
    report = run_retrieval(documents, cases, gemma)
    assert report.recall1 >= 0.80
    assert report.recall3 >= 0.93
    assert report.by_tag["cross_language"] >= 0.80


@pytest.mark.model
def test_gemma_ingest_index_and_semantic_search_end_to_end(gemma, tmp_path):
    db = open_db(tmp_path / "most.db")
    index = VectorIndex(tmp_path, gemma.model_id, gemma.dimensions)
    ingest_pdf(pdf_factory.retrieval_corpus(tmp_path / "retrieval.pdf"), "Study", db, gemma, index)
    snapshot = load_snapshot(db, index)
    hits = search_chunks("A quantum factoring machine makes old encrypted messages readable", snapshot, gemma, k=3)
    titles = [snapshot.titles[snapshot.chunk_section_idx[h.index]] for h in hits]
    assert "Public-Key Cryptography" in titles
