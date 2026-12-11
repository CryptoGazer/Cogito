from most.__main__ import main
from tests.unit import pdf_factory as pf


def test_cli_ingest_then_library_listing(tmp_path, data_dir, monkeypatch, capsys):
    monkeypatch.setenv("MOST_PROFILE", "fake")
    pdf = pf.with_toc(tmp_path / "crypto.pdf")
    assert main(["ingest", str(pdf), "--subject", "Crypto"]) == 0
    out = capsys.readouterr().out
    assert "ready" in out and "3 sections" in out


def test_cli_ingest_rejects_scan_with_message(tmp_path, data_dir, monkeypatch, capsys):
    monkeypatch.setenv("MOST_PROFILE", "fake")
    assert main(["ingest", str(pf.images_only(tmp_path / "scan.pdf")), "--subject", "X"]) == 2
    assert "OCRmyPDF" in capsys.readouterr().err


def test_cli_check_on_fake_profile(data_dir, monkeypatch, capsys):
    monkeypatch.setenv("MOST_PROFILE", "fake")
    assert main(["check"]) == 0
    assert "embed" in capsys.readouterr().out


def _ingest(tmp_path, monkeypatch):
    monkeypatch.setenv("MOST_PROFILE", "fake")
    main(["ingest", str(pf.with_toc(tmp_path / "crypto.pdf")), "--subject", "Crypto"])


def test_cli_probe_json_matches_engine(tmp_path, data_dir, monkeypatch, capsys):
    import json
    from most.engine.pipeline import decision_to_json
    from most.engine.progress import ProgressState
    from most.engine.types import Post
    from most.runtime import Runtime
    _ingest(tmp_path, monkeypatch)
    capsys.readouterr()
    text = "RSA. Public key cryptography uses a pair of keys. The modulus is the product of two primes."
    assert main(["probe", text, "--at", "rsa", "--json"]) == 0
    got = json.loads(capsys.readouterr().out)
    rt = Runtime.open()
    rsa = next(int(i) for i, t in zip(rt.snapshot.section_ids, rt.snapshot.titles) if t == "RSA")
    want = decision_to_json(rt.engine.evaluate(Post(text), ProgressState(picked=frozenset({rsa}))))
    assert got == want


def test_cli_probe_human_output_names_decision_and_rules(tmp_path, data_dir, monkeypatch, capsys):
    _ingest(tmp_path, monkeypatch)
    capsys.readouterr()
    main(["probe", "my cat loves pizza"])
    out = capsys.readouterr().out
    assert "WAIT" in out and "background" in out


def test_cli_search_lists_sections(tmp_path, data_dir, monkeypatch, capsys):
    _ingest(tmp_path, monkeypatch)
    capsys.readouterr()
    assert main(["search", "Diffie-Hellman key exchange", "-k", "2"]) == 0
    out = capsys.readouterr().out
    assert out.count("\n") >= 2 and "Diffie-Hellman" in out


def test_cli_eval_cases_prints_metrics_and_failures(tmp_path, data_dir, monkeypatch, capsys):
    _ingest(tmp_path, monkeypatch)
    f = tmp_path / "cases.toml"
    f.write_text('[[case]]\nid="rsa"\npost="RSA. Public key cryptography uses a pair of keys."\nat=["RSA"]\n'
                 'expect="RSA"\ntags=["direct"]\n\n[[case]]\nid="cat"\npost="my cat loves pizza"\nexpect="none"\n'
                 'tags=["off_topic"]\n', encoding="utf-8")
    capsys.readouterr()
    assert main(["eval", "cases", "--file", str(f)]) == 0
    out = capsys.readouterr().out
    assert "hit@1" in out and "false shows" in out


def test_cli_eval_sweep_prints_grid(tmp_path, data_dir, monkeypatch, capsys):
    _ingest(tmp_path, monkeypatch)
    f = tmp_path / "cases.toml"
    f.write_text('[[case]]\nid="cat"\npost="my cat loves pizza"\nexpect="none"\n', encoding="utf-8")
    capsys.readouterr()
    assert main(["eval", "sweep", "--file", str(f)]) == 0
    assert capsys.readouterr().out.count("\n") > 5


def test_cli_eval_sweep_takes_its_grid_from_the_command_line(tmp_path, data_dir, monkeypatch, capsys):
    _ingest(tmp_path, monkeypatch)
    f = tmp_path / "cases.toml"
    f.write_text('[[case]]\nid="cat"\npost="my cat loves pizza"\nexpect="none"\n', encoding="utf-8")
    capsys.readouterr()
    assert main(["eval", "sweep", "--file", str(f), "--z-min", "2.5", "3.5", "--delta", "1.5"]) == 0
    rows = [line.split()[:2] for line in capsys.readouterr().out.splitlines()[1:] if line.strip()]
    assert rows == [["2.5", "1.5"], ["3.5", "1.5"]]


def test_cli_serve_runs_uvicorn_on_localhost(data_dir, monkeypatch):
    import uvicorn

    from most.__main__ import main
    seen = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, host, port, **kw: seen.update(host=host, port=port, app=app))
    assert main(["serve", "--port", "8799"]) == 0
    assert seen["host"] == "127.0.0.1" and seen["port"] == 8799
    assert seen["app"].title == "Cogito"


def test_cli_book_terms_fills_a_library_ingested_before_them(tmp_path, data_dir, monkeypatch, capsys):
    from most.store.db import open_db

    monkeypatch.setenv("MOST_PROFILE", "fake")
    assert main(["ingest", str(pf.with_book_terms(tmp_path / "ds.pdf")), "--subject", "DS"]) == 0
    db = open_db()
    db.execute("delete from term where source='book'")
    db.commit()
    capsys.readouterr()
    assert main(["book-terms"]) == 0
    assert "11 book terms" in capsys.readouterr().out
    assert db.execute("select count(*) from term where source='book'").fetchone()[0] == 11


def _cut_by_pages(db):
    """Make the library look ingested before P9: 2.2's chunk starts with the end of 2.1 on the shared page."""
    sid = db.execute("select id from section where title like '2.2%'").fetchone()[0]
    db.execute("delete from chunk where section_id = ?", (sid,))
    db.execute("insert into chunk(section_id, page, text, tokens) values (?, 2, ?, 9)",
               (sid, "Collisions end the story of hashing. 2.2 Balanced Search Trees"))
    db.commit()
    return sid


def test_cli_rechunk_recuts_an_old_library_and_reindexes_it(tmp_path, data_dir, monkeypatch, capsys):
    from most.config import load_config
    from most.models.client import make_embedder
    from most.store.db import open_db
    from most.store.index import VectorIndex

    monkeypatch.setenv("MOST_PROFILE", "fake")
    assert main(["ingest", str(pf.with_shared_pages(tmp_path / "t.pdf")), "--subject", "DS"]) == 0
    db = open_db()
    sid = _cut_by_pages(db)
    capsys.readouterr()
    assert main(["rechunk"]) == 0
    assert "1 sections re-cut" in capsys.readouterr().out
    texts = " ".join(r[0] for r in db.execute("select text from chunk where section_id = ?", (sid,)))
    assert texts.startswith("2.2 Balanced Search Trees") and "Collisions" not in texts
    emb = make_embedder(load_config().profile)
    idx = VectorIndex(data_dir, emb.model_id, emb.dimensions)
    assert set(idx.load("chunk_ids").tolist()) == {r[0] for r in db.execute("select id from chunk")}
    assert main(["rechunk"]) == 0
    assert "0 sections re-cut" in capsys.readouterr().out


def test_cli_rechunk_builds_the_whole_index_of_a_new_embedding_model(tmp_path, data_dir, monkeypatch, capsys):
    # The owner moved the library from Qwen3-Embedding-4B to EmbeddingGemma (2026-12-10): nothing is re-cut,
    # yet the new model's index must get every chunk, summary and section vector.
    import most.__main__ as cli
    from most.models.fake import FakeEmbedder
    from most.store.db import open_db
    from most.store.index import VectorIndex

    monkeypatch.setenv("MOST_PROFILE", "fake")
    assert main(["ingest", str(pf.with_shared_pages(tmp_path / "t.pdf")), "--subject", "DS"]) == 0
    monkeypatch.setattr(cli, "make_embedder", lambda profile: FakeEmbedder("another-embed-256"))
    capsys.readouterr()
    assert main(["rechunk"]) == 0
    assert "0 sections re-cut" in capsys.readouterr().out
    idx = VectorIndex(data_dir, "another-embed-256", FakeEmbedder.dim)
    db = open_db()
    assert set(idx.load("chunk_ids").tolist()) == {r[0] for r in db.execute("select id from chunk")}
    assert len(idx.load("sections")) == db.execute("select count(*) from section").fetchone()[0]


def test_cli_rechunk_changes_nothing_when_the_embed_server_is_down(tmp_path, data_dir, monkeypatch, capsys):
    import most.__main__ as cli
    from most.models.client import ModelError
    from most.models.fake import FakeEmbedder
    from most.store.db import open_db

    monkeypatch.setenv("MOST_PROFILE", "fake")
    assert main(["ingest", str(pf.with_shared_pages(tmp_path / "t.pdf")), "--subject", "DS"]) == 0
    db = open_db()
    sid = _cut_by_pages(db)

    class Down(FakeEmbedder):
        def embed_docs(self, texts, titles, subjects=None, materials=None):
            raise ModelError("embed: server unreachable")
    monkeypatch.setattr(cli, "make_embedder", lambda profile: Down())
    assert main(["rechunk"]) == 3
    assert "unreachable" in capsys.readouterr().err
    assert db.execute("select text from chunk where section_id = ?", (sid,)).fetchone()[0].startswith("Collisions")
