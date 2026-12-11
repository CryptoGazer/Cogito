from most.eval.retrieval import load_retrieval_set, run_retrieval
from most.models.fake import FakeEmbedder


DATA = '''
[[document]]
id = "rsa"
subject = "Security"
material = "Crypto"
title = "Public-Key Cryptography"
text = "rsa public private key modulus primes encryption decryption"

[[document]]
id = "fourier"
subject = "Signals"
material = "Signal Processing"
title = "Fourier Series"
text = "fourier cosine sine frequency spectrum periodic signal"

[[case]]
id = "private-key"
query = "private key encryption modulus"
expect = ["rsa"]
tags = ["direct"]

[[case]]
id = "waves"
query = "cosine frequency signal"
expect = ["fourier"]
avoid = ["rsa"]
tags = ["trap"]
'''


def test_load_and_run_retrieval_set(tmp_path):
    path = tmp_path / "cases.toml"
    path.write_text(DATA, encoding="utf-8")
    documents, cases = load_retrieval_set(path)
    report = run_retrieval(documents, cases, FakeEmbedder())
    assert report.recall1 == 1.0
    assert report.recall3 == 1.0
    assert report.mrr == 1.0
    assert report.trap_top3_rate == 1.0
    assert report.by_tag == {"direct": 1.0, "trap": 1.0}
    assert len(report.results) == 2


def test_cli_eval_retrieval_prints_library_metrics(tmp_path, monkeypatch, capsys):
    from most.__main__ import main

    path = tmp_path / "cases.toml"
    path.write_text(DATA, encoding="utf-8")
    monkeypatch.setenv("MOST_PROFILE", "fake")
    assert main(["eval", "retrieval", "--file", str(path)]) == 0
    out = capsys.readouterr().out
    assert "recall@1" in out and "MRR" in out and "p95" in out


# ---------- retrieval over a whole ingested library, scored per section ----------

LIBRARY_CASES = '''
[[case]]
id = "rsa"
query = "rsa public key modulus"
expect = ["RSA"]
tags = ["direct"]

[[case]]
id = "dh"
query = "Diffie-Hellman key exchange"
expect = ["Diffie-Hellman", "RSA"]
tags = ["direct", "two_ok"]
'''


def _library(tmp_path):
    from most.engine.snapshot import load_snapshot
    from most.library.ingest import ingest_pdf
    from most.store.db import open_db
    from most.store.index import VectorIndex
    from tests.unit import pdf_factory as pf
    db, emb = open_db(tmp_path / "most.db"), FakeEmbedder()
    idx = VectorIndex(tmp_path, emb.model_id)
    ingest_pdf(pf.with_toc(tmp_path / "a.pdf"), "Crypto", db, emb, idx)
    return load_snapshot(db, idx), emb


def test_library_cases_rank_sections_by_their_best_chunk(tmp_path):
    from most.eval.retrieval import load_library_cases, run_library_retrieval
    snap, emb = _library(tmp_path)
    path = tmp_path / "cases.toml"
    path.write_text(LIBRARY_CASES, encoding="utf-8")
    report = run_library_retrieval(load_library_cases(path, snap.titles), snap, emb)
    assert [r.case.id for r in report.results] == ["rsa", "dh"]
    assert report.recall3 == 1.0
    for r in report.results:
        titles = [t for t, _ in r.top]
        assert len(titles) == len(set(titles))  # one entry per section, not per chunk
        assert titles[r.rank - 1] in r.case.expect
    assert report.by_tag["direct"] == 1.0 and report.query_p50_ms >= 0


def test_library_cases_with_unknown_section_titles_are_rejected(tmp_path):
    import pytest
    from most.eval.retrieval import load_library_cases
    snap, _ = _library(tmp_path)
    path = tmp_path / "cases.toml"
    path.write_text(LIBRARY_CASES.replace('expect = ["RSA"]', 'expect = ["RSA Cryptosystem"]'), encoding="utf-8")
    with pytest.raises(ValueError, match="RSA Cryptosystem"):
        load_library_cases(path, snap.titles)
