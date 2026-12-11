"""An uploaded file is read as few times as it can be (code review): the API hashes it while it copies it and
hands the hash on; a text file is read once for the binary check, its text and its hash. The CLI still hashes itself."""
import hashlib
from pathlib import Path

import pytest

import most.library.ingest as ingest
from most.models.fake import FakeEmbedder
from most.store.db import open_db
from most.store.index import VectorIndex
from tests.unit import pdf_factory as pf
from tests.unit.test_api import client, upload  # noqa: F401 - the fixture


def no_second_hash(monkeypatch):
    def refuse(path):
        raise AssertionError(f"hashed again: {path}")
    monkeypatch.setattr(ingest, "_hash", refuse)


def test_a_text_file_is_read_once(tmp_path, monkeypatch):
    path = tmp_path / "notes.md"
    path.write_text("# Paging\n\nA page table maps virtual pages to frames.\n\n# TLB\n\nA cache of translations.\n")
    reads = []
    real = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda self: reads.append(self) or real(self))
    no_second_hash(monkeypatch)
    db = open_db(tmp_path / "most.db")
    emb = FakeEmbedder()
    mid = ingest.ingest_text(path, "OS", db, emb, VectorIndex(tmp_path, emb.model_id))
    assert reads == [path]
    stored = db.execute("select file_hash from material where id = ?", (mid,)).fetchone()[0]
    assert stored == hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize("name", ["book.pdf", "notes.md"])
def test_the_api_hashes_while_it_copies(client, tmp_path, monkeypatch, name):  # noqa: F811
    path = tmp_path / name
    if name.endswith(".pdf"):
        pf.with_toc(path)
    else:
        path.write_text("# Paging\n\nA page table maps virtual pages to frames.\n")
    no_second_hash(monkeypatch)
    job = upload(client, path)
    assert job["state"] == "done", job
    stored = client.rt.db.execute("select file_hash, path from material where id = ?", (job["material_id"],)).fetchone()
    assert stored[0] == hashlib.sha256(path.read_bytes()).hexdigest() and Path(stored[1]).read_bytes() == path.read_bytes()


def test_the_cli_path_still_hashes_by_itself(tmp_path):
    db = open_db(tmp_path / "most.db")
    emb = FakeEmbedder()
    mid = ingest.ingest_path(pf.with_toc(tmp_path / "a.pdf"), "Crypto", db, emb, VectorIndex(tmp_path, emb.model_id))
    stored = db.execute("select file_hash from material where id = ?", (mid,)).fetchone()[0]
    assert stored == hashlib.sha256((tmp_path / "a.pdf").read_bytes()).hexdigest()
