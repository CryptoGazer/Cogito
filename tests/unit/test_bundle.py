"""Library export and import (owner, 2026-12-10): mark up on the 4090, carry the library to this laptop or to
the demo one. Books, markup, vectors and the person's state travel together; the same book is replaced."""
import json
import zipfile
from pathlib import Path

import numpy as np
import pytest

from most.config import EngineParams
from most.engine.pipeline import Engine
from most.engine.progress import ProgressState
from most.engine.recommend.base import ThresholdRecommender
from most.engine.snapshot import load_snapshot
from most.engine.types import Post
from most.library.bundle import BundleError, export_library, import_library
from most.library.ingest import ingest_pdf, refresh_library
from most.models.client import ModelError
from most.models.fake import FakeEmbedder
from most.store.db import open_db
from most.store.index import VectorIndex
from tests.unit import pdf_factory as pf

POST = "RSA. Public key cryptography uses a pair of keys. The modulus is the product of two primes."


class Lib:
    """One library on one machine: a data folder with its database and vector index."""

    def __init__(self, root, embedder=None):
        root.mkdir(parents=True, exist_ok=True)
        self.root, self.db = root, open_db(root / "most.db")
        self.emb = embedder or FakeEmbedder()
        self.idx = VectorIndex(root, self.emb.model_id)

    def sid(self, title):
        return self.db.execute("select id from section where title = ?", (title,)).fetchone()[0]

    def one(self, sql, *args):
        row = self.db.execute(sql, args).fetchone()
        return None if row is None else tuple(row)

    def top(self, picked_titles=("RSA",)):
        snap = load_snapshot(self.db, self.idx)
        d = Engine(snap, self.emb, ThresholdRecommender(), EngineParams()).evaluate(
            Post(POST), ProgressState(picked=frozenset(self.sid(t) for t in picked_titles)))
        top = d.trace.top[0]
        return top.title, round(top.s, 5)


def marked_up(root):
    """A library after markup on the big machine, with a person's state in it."""
    a = Lib(root)
    pdf = pf.with_toc(root.parent / f"{root.name}-crypto.pdf")
    mid = ingest_pdf(pdf, "Crypto", a.db, a.emb, a.idx)
    rsa, intro = a.sid("RSA"), a.sid("Intro")
    db = a.db
    db.execute("update section set summary = 'RSA encrypts with a public key.', markup = 'done', "
               "markup_model_id = 'qwen3.8-27b' where id = ?", (rsa,))
    db.execute("insert into section_topic(section_id, topic) values (?, 'public key cryptography')", (rsa,))
    skill = db.execute("insert into skill(name) values ('modular exponentiation')").lastrowid
    db.execute("insert into section_skill(section_id, skill_id, q) values (?, ?, 0.8)", (rsa, skill))
    db.execute("insert into edge_sim(a, b, kind, weight) values (?, ?, 'prereq', 1)", (rsa, intro))
    db.execute("insert into term(section_id, term, weight, source, origin) values (?, 'trapdoor', 0.9, 'user', 'trapdoor')",
               (rsa,))
    db.execute("update section set status = 'done' where id = ?", (intro,))
    db.execute("insert into setting(key, value) values ('active', ?)", (json.dumps([rsa]),))
    db.execute("insert into progress(material_id, last_page, last_section_id, updated_at) values (?, 4, ?, 100)",
               (mid, rsa))
    db.execute("insert into reading(material_id, section_id, page, ts_from, ts_to) values (?, ?, 4, 90, 100)", (mid, rsa))
    db.execute("insert into task(material_id, section_id, label, page, status) values (?, ?, 'Problem 1', 4, 'done')",
               (mid, rsa))
    db.execute("update subject set plan_text = 'exam on Friday', vibe = 'heavy'")
    db.commit()
    assert refresh_library(db, a.emb, a.idx)
    return a, pdf


def test_round_trip_carries_books_markup_vectors_and_state(tmp_path):
    a, pdf = marked_up(tmp_path / "gpu")
    out = export_library(a.db, a.root, tmp_path / "cogito-library.zip")
    assert out.materials == ["crypto"] or len(out.materials) == 1

    b = Lib(tmp_path / "demo")
    rep = import_library(b.db, b.root, out.path, b.emb, b.idx)
    assert len(rep.added) == 1 and rep.replaced == [] and not rep.needs_embedding

    m = dict(zip(("id", "path", "title"), b.one("select id, path, title from material")))
    assert m["path"].startswith(str(b.root)) and open(m["path"], "rb").read() == pdf.read_bytes()
    assert [r[0] for r in b.db.execute("select title from section order by ord")] == ["Intro", "RSA", "Diffie-Hellman"]
    rsa, intro = b.sid("RSA"), b.sid("Intro")
    assert b.one("select summary, markup, markup_model_id from section where id = ?", rsa) == \
        ("RSA encrypts with a public key.", "done", "qwen3.8-27b")
    assert b.one("select status from section where id = ?", intro)[0] == "done"
    assert b.one("select topic from section_topic where section_id = ?", rsa)[0] == "public key cryptography"
    assert b.one("select s.name, q from section_skill k join skill s on s.id = k.skill_id where section_id = ?", rsa) == \
        ("modular exponentiation", 0.8)
    assert b.one("select b from edge_sim where a = ? and kind = 'prereq'", rsa)[0] == intro
    assert b.one("select term from term where section_id = ? and source = 'user'", rsa)[0] == "trapdoor"
    assert json.loads(b.one("select value from setting where key = 'active'")[0]) == [rsa]
    assert b.one("select last_page, last_section_id from progress where material_id = ?", m["id"]) == (4, rsa)
    assert b.one("select section_id, page from reading") == (rsa, 4)
    assert b.one("select label, status, section_id from task") == ("Problem 1", "done", rsa)
    assert b.one("select name, plan_text, vibe from subject") == ("Crypto", "exam on Friday", "heavy")

    chunk_ids = sorted(r[0] for r in b.db.execute("select id from chunk"))
    assert sorted(b.idx.load("chunk_ids").tolist()) == chunk_ids
    assert b.idx.load("summary_ids").tolist() == [rsa]
    assert b.top() == a.top()  # the engine sees the same library


def test_the_same_book_is_replaced_by_the_bundle(tmp_path):
    a, pdf = marked_up(tmp_path / "gpu")
    bundle = export_library(a.db, a.root, tmp_path / "lib.zip").path
    b = Lib(tmp_path / "demo")
    copy = tmp_path / "local-copy.pdf"
    copy.write_bytes(pdf.read_bytes())
    ingest_pdf(copy, "Crypto", b.db, b.emb, b.idx)  # the same file, without markup
    assert b.one("select count(*) from material")[0] == 1

    rep = import_library(b.db, b.root, bundle, b.emb, b.idx)
    assert len(rep.replaced) == 1 and rep.added == []
    assert b.one("select count(*) from material")[0] == 1 and b.one("select count(*) from section")[0] == 3
    assert b.one("select markup from section where id = ?", b.sid("RSA"))[0] == "done"
    chunk_ids = sorted(r[0] for r in b.db.execute("select id from chunk"))
    assert sorted(b.idx.load("chunk_ids").tolist()) == chunk_ids  # no vectors of the old copy left
    assert b.top() == a.top()


def test_other_books_on_the_target_stay(tmp_path):
    a, _ = marked_up(tmp_path / "gpu")
    bundle = export_library(a.db, a.root, tmp_path / "lib.zip").path
    b = Lib(tmp_path / "demo")
    ingest_pdf(pf.with_headings(tmp_path / "signals.pdf"), "Signals", b.db, b.emb, b.idx)
    import_library(b.db, b.root, bundle, b.emb, b.idx)
    assert sorted(r[0] for r in b.db.execute("select name from subject")) == ["Crypto", "Signals"]
    assert b.one("select count(*) from material")[0] == 2
    assert load_snapshot(b.db, b.idx).n == 6


def test_export_of_chosen_books_only(tmp_path):
    a, _ = marked_up(tmp_path / "gpu")
    other = ingest_pdf(pf.with_headings(tmp_path / "signals.pdf"), "Signals", a.db, a.emb, a.idx)
    out = export_library(a.db, a.root, tmp_path / "lib.zip", material_ids={other})
    assert len(out.materials) == 1
    b = Lib(tmp_path / "demo")
    import_library(b.db, b.root, out.path, b.emb, b.idx)
    assert [r[0] for r in b.db.execute("select name from subject")] == ["Signals"]
    assert b.one("select value from setting where key = 'active'") is None  # RSA is not in this bundle


class Down(FakeEmbedder):
    """This laptop runs another embedding model, and its server is off."""

    def __init__(self):
        super().__init__("other-embed")

    def embed_docs(self, *a, **k):
        raise ModelError("embed: cannot reach the server")

    embed_queries = embed_docs


def test_other_embedding_model_keeps_markup_and_waits_for_vectors(tmp_path):
    a, _ = marked_up(tmp_path / "gpu")
    bundle = export_library(a.db, a.root, tmp_path / "lib.zip").path
    b = Lib(tmp_path / "demo", Down())
    rep = import_library(b.db, b.root, bundle, b.emb, b.idx)
    assert rep.needs_embedding and len(rep.added) == 1
    assert b.one("select markup from section where id = ?", b.sid("RSA"))[0] == "done"
    carried = VectorIndex(b.root, a.emb.model_id)  # the bundle's vectors wait under their own model
    assert sorted(carried.load("chunk_ids").tolist()) == sorted(r[0] for r in b.db.execute("select id from chunk"))


def test_a_bad_file_is_refused_and_changes_nothing(tmp_path):
    b = Lib(tmp_path / "demo")
    junk = tmp_path / "junk.zip"
    junk.write_bytes(b"not a zip")
    with pytest.raises(BundleError):
        import_library(b.db, b.root, junk, b.emb, b.idx)
    other = tmp_path / "other.zip"
    with zipfile.ZipFile(other, "w") as z:
        z.writestr("manifest.json", json.dumps({"format": "something-else"}))
    with pytest.raises(BundleError):
        import_library(b.db, b.root, other, b.emb, b.idx)
    assert b.one("select count(*) from material")[0] == 0


def test_a_book_whose_file_is_gone_still_exports(tmp_path):
    a, pdf = marked_up(tmp_path / "gpu")
    pdf.unlink()
    out = export_library(a.db, a.root, tmp_path / "lib.zip")
    assert len(out.missing_files) == 1
    b = Lib(tmp_path / "demo")
    import_library(b.db, b.root, out.path, b.emb, b.idx)
    assert b.one("select count(*) from section")[0] == 3


def test_cli_export_then_import(tmp_path, monkeypatch, capsys):
    from most.__main__ import main
    monkeypatch.setenv("MOST_PROFILE", "fake")
    monkeypatch.setenv("MOST_DATA_DIR", str(tmp_path / "gpu"))
    assert main(["ingest", str(pf.with_toc(tmp_path / "crypto.pdf")), "--subject", "Crypto"]) == 0
    assert main(["export", str(tmp_path / "lib.zip")]) == 0
    assert "1 book" in capsys.readouterr().out
    monkeypatch.setenv("MOST_DATA_DIR", str(tmp_path / "demo"))
    assert main(["import", str(tmp_path / "lib.zip")]) == 0
    assert "added 1" in capsys.readouterr().out
    assert main(["import", str(tmp_path / "missing.zip")]) == 2


def test_api_export_and_import(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from most.api.app import create_app
    monkeypatch.setenv("MOST_PROFILE", "fake")
    monkeypatch.setenv("MOST_DATA_DIR", str(tmp_path / "gpu"))
    a, _ = marked_up(tmp_path / "gpu")
    a.db.close()
    with TestClient(create_app()) as c:
        r = c.get("/api/library/export")
        assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
        assert "cogito-library" in r.headers["content-disposition"]
        data = r.content
    assert not list((tmp_path / "gpu" / "exports").glob("*.zip"))  # the server keeps no copy
    monkeypatch.setenv("MOST_DATA_DIR", str(tmp_path / "demo"))
    with TestClient(create_app()) as c:
        r = c.post("/api/library/import", files={"file": ("lib.zip", data, "application/zip")})
        assert r.status_code == 200 and len(r.json()["added"]) == 1
        lib = c.get("/api/library").json()
        assert lib["subjects"][0]["name"] == "Crypto"
        assert c.post("/api/probe", json={"text": POST}).json()["decision"]["trace"]["top"][0]["title"] == "RSA"
        assert c.post("/api/library/import", files={"file": ("x.zip", b"junk", "application/zip")}).status_code == 422


def test_export_while_the_library_is_being_rebuilt(tmp_path):
    """The server rebuilds the index in the background at start; an export may run at the same time.
    On Windows a file being read cannot be replaced: the two must take turns."""
    import threading
    a, _ = marked_up(tmp_path / "gpu")
    errors = []

    def rebuild():
        try:
            for _ in range(25):
                assert refresh_library(open_db(a.root / "most.db"), a.emb, a.idx) or True
                from most.library.ingest import rebuild_library
                rebuild_library(open_db(a.root / "most.db"), a.emb, a.idx, lambda *x: None)
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    def export():
        try:
            for i in range(25):
                export_library(open_db(a.root / "most.db"), a.root, tmp_path / f"lib{i}.zip")
                load_snapshot(open_db(a.root / "most.db"), a.idx)
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=rebuild), threading.Thread(target=export)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []


# ---------- #40: a crafted bundle must not write outside materials/ ----------

def test_a_crafted_file_hash_cannot_write_outside_materials(tmp_path):
    a, _ = marked_up(tmp_path / "gpu")
    good = export_library(a.db, a.root, tmp_path / "lib.zip").path
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(good) as zin, zipfile.ZipFile(bad, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "rows.json":
                rows = json.loads(data)
                for m in rows["material"]:
                    m["file_hash"] = "../../escaped"
                data = json.dumps(rows).encode()
            zout.writestr(item, data)
    b = Lib(tmp_path / "demo")
    try:
        import_library(b.db, b.root, bad, b.emb, b.idx)
    except BundleError:
        pass
    inside = (b.root / "materials").resolve()
    outside = [p for p in tmp_path.rglob("*escaped*") if not p.resolve().is_relative_to(inside)]
    assert outside == []
    for (path,) in b.db.execute("select path from material"):
        assert Path(path).resolve().is_relative_to((b.root / "materials").resolve())


# ---------- #41 ----------

def test_an_empty_plan_in_the_bundle_does_not_erase_the_local_one(tmp_path):
    a, pdf = marked_up(tmp_path / "gpu")
    a.db.execute("update subject set plan_text = '', vibe = ''")
    a.db.commit()
    bundle = export_library(a.db, a.root, tmp_path / "lib.zip").path
    b = Lib(tmp_path / "demo")
    b.db.execute("insert into subject(name, plan_text, vibe) values ('Crypto', 'my own plan', 'light')")
    b.db.commit()
    import_library(b.db, b.root, bundle, b.emb, b.idx)
    assert b.one("select plan_text, vibe from subject where name = 'Crypto'") == ("my own plan", "light")


def test_a_plan_in_the_bundle_comes_along(tmp_path):
    a, _ = marked_up(tmp_path / "gpu")  # plan «exam on Friday», vibe heavy
    bundle = export_library(a.db, a.root, tmp_path / "lib.zip").path
    b = Lib(tmp_path / "demo")
    b.db.execute("insert into subject(name, plan_text, vibe) values ('Crypto', 'old plan', 'light')")
    b.db.commit()
    import_library(b.db, b.root, bundle, b.emb, b.idx)
    assert b.one("select plan_text, vibe from subject where name = 'Crypto'") == ("exam on Friday", "heavy")


def test_broken_vectors_in_the_bundle_change_nothing(tmp_path):
    a, _ = marked_up(tmp_path / "gpu")
    good = export_library(a.db, a.root, tmp_path / "lib.zip").path
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(good) as zin, zipfile.ZipFile(bad, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            zout.writestr(item, b"not numpy" if item.filename.endswith("/chunks.npy") else data)
    b = Lib(tmp_path / "demo")
    with pytest.raises(BundleError):
        import_library(b.db, b.root, bad, b.emb, b.idx)
    assert b.one("select count(*) from material")[0] == 0 and not (b.root / "index").exists() or \
        not VectorIndex(b.root, a.emb.model_id).exists("chunk_ids")
