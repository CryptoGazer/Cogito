"""Review of the library (docs/bugs.md #42, #43)."""
from fastapi.testclient import TestClient

from most.engine.snapshot import load_snapshot
from most.library.ingest import ingest_pdf, ingest_text, set_section_kind
from most.models.fake import FakeEmbedder
from most.store.db import open_db
from most.store.index import VectorIndex
from tests.unit import pdf_factory as pf


def lib(tmp_path):
    db, emb = open_db(tmp_path / "most.db"), FakeEmbedder()
    return db, emb, VectorIndex(tmp_path, emb.model_id, emb.dimensions)


def test_marking_every_section_service_does_not_break_the_rebuild(tmp_path):  # #42.1
    db, emb, idx = lib(tmp_path)
    ingest_pdf(pf.with_toc(tmp_path / "a.pdf"), "Crypto", db, emb, idx)
    for (sid,) in db.execute("select id from section").fetchall():
        set_section_kind(db, sid, "service", emb, idx)
    assert load_snapshot(db, idx).chunk_embs.shape[0] == 0


def test_a_service_section_does_not_match_by_its_user_terms(tmp_path):  # #42.2
    db, emb, idx = lib(tmp_path)
    ingest_pdf(pf.with_toc(tmp_path / "a.pdf"), "Crypto", db, emb, idx)
    rsa = db.execute("select id from section where title = 'RSA'").fetchone()[0]
    db.execute("insert into term(section_id, term, weight, source, origin) values (?, 'trapdoor', 0.9, 'user', 'trapdoor')", (rsa,))
    db.commit()
    set_section_kind(db, rsa, "service", emb, idx)
    hits = load_snapshot(db, idx).dictionary.find("a trapdoor function")
    assert all(h.section_id != rsa for h in hits)


def test_markdown_with_a_byte_order_mark_keeps_its_first_heading(tmp_path):  # #42.3
    db, emb, idx = lib(tmp_path)
    md = tmp_path / "notes.md"
    md.write_bytes("﻿# Fourier Series\n\nEvery periodic signal is a sum of sines.\n\n# Sampling\n\nNyquist rate.\n".encode("utf-8"))
    ingest_text(md, "Signals", db, emb, idx)
    assert [r[0] for r in db.execute("select title from section order by ord")][:1] == ["Fourier Series"]


def test_an_edited_term_reaches_the_engine_at_once(tmp_path, monkeypatch):  # #43.1
    monkeypatch.setenv("MOST_PROFILE", "fake")
    monkeypatch.setenv("MOST_DATA_DIR", str(tmp_path / "data"))
    from most.api.app import create_app
    from tests.unit.test_api import upload
    app = create_app()
    with TestClient(app) as c:
        upload(c, pf.with_toc(tmp_path / "crypto.pdf"))
        tid = c.app.state.rt.db.execute("select id from term where term = 'rsa'").fetchone()[0]
        assert c.patch(f"/api/terms/{tid}", json={"term": "trapdoor permutation", "weight": 0.9}).status_code == 200
        assert "trapdoor permutation" in c.app.state.rt.snapshot.dictionary.entries


def test_the_markup_service_uses_the_runtime_database(tmp_path, monkeypatch):  # #43.2
    from most.library.markup_service import LibraryMarkup

    monkeypatch.setenv("MOST_DATA_DIR", str(tmp_path / "elsewhere"))
    db, emb, idx = lib(tmp_path)
    mid = ingest_pdf(pf.with_toc(tmp_path / "a.pdf"), "Crypto", db, emb, idx)

    class Rt:
        db_path = tmp_path / "most.db"
        index, embedder = idx, emb

    svc = LibraryMarkup(Rt(), setup=None, index_lock=None, local_index=False)
    job = svc.enqueue(mid)
    svc.close()
    assert db.execute("select count(*) from job where id = ?", (job,)).fetchone()[0] == 1
