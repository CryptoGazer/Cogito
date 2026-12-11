import time

import pytest
from fastapi.testclient import TestClient

from most.api.app import create_app
from most.engine.pipeline import decision_to_json
from most.engine.progress import ProgressState
from most.engine.types import Post
from tests.unit import pdf_factory as pf

RSA_POST = "RSA. Public key cryptography uses a pair of keys. The modulus is the product of two primes."


@pytest.fixture
def client(data_dir, monkeypatch):
    monkeypatch.setenv("MOST_PROFILE", "fake")
    app = create_app()
    with TestClient(app) as c:
        c.rt = app.state.rt
        yield c


def upload(client, path, subject="Crypto"):
    with open(path, "rb") as f:
        r = client.post("/api/materials", files={"file": (path.name, f, "application/pdf")}, data={"subject": subject})
    assert r.status_code == 202
    job = r.json()["job_id"]
    for _ in range(200):
        j = client.get(f"/api/jobs/{job}").json()
        if j["state"] in ("done", "error"):
            return j
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_health_and_capabilities(client):
    assert client.get("/health").json()["ok"] is True
    caps = client.get("/api/capabilities").json()
    # the recommender that acts (owner, 2026-12-11: only PageRank; MOST_RECOMMENDER=v0 brings back the threshold)
    assert caps["recommender"] == "pagerank" and caps["vlm"] == "stub" and caps["reader"] == "embedpdf"
    assert caps["embed"] == "fake"
    assert caps["embed_model_id"] == "fake-embed-256" and caps["embed_dimensions"] == 256


def test_upload_reaches_library(client, tmp_path):
    j = upload(client, pf.with_toc(tmp_path / "crypto.pdf"))
    assert j["state"] == "done" and j["material_id"]
    lib = client.get("/api/library").json()
    mat = lib["subjects"][0]["materials"][0]
    assert lib["subjects"][0]["name"] == "Crypto" and mat["status"] == "ready"
    assert [s["title"] for s in mat["sections"]] == ["Intro", "RSA", "Diffie-Hellman"]
    assert all(s["chunks"] > 0 for s in mat["sections"])


def test_scan_upload_fails_with_message(client, tmp_path):
    j = upload(client, pf.images_only(tmp_path / "scan.pdf"))
    assert j["state"] == "error" and "OCRmyPDF" in j["error"]


def test_a_refused_upload_leaves_no_file_behind_but_never_deletes_a_book(client, data_dir, tmp_path):
    store = data_dir / "materials"
    book = upload(client, pf.with_toc(tmp_path / "crypto.pdf"))
    kept = sorted(p.name for p in store.iterdir())
    assert upload(client, pf.images_only(tmp_path / "scan.pdf"))["state"] == "error"
    assert sorted(p.name for p in store.iterdir()) == kept  # docs/bugs.md #58: the refused scan is gone
    assert client.get(f"/api/materials/{book['material_id']}/file").status_code == 200


def test_material_file_and_chunk_endpoints(client, tmp_path):
    j = upload(client, pf.with_toc(tmp_path / "crypto.pdf"))
    r = client.get(f"/api/materials/{j['material_id']}/file")
    assert r.status_code == 200 and r.content[:4] == b"%PDF"
    sec = client.get("/api/library").json()["subjects"][0]["materials"][0]["sections"][1]
    detail = client.get(f"/api/sections/{sec['id']}").json()
    assert detail["title"] == "RSA" and detail["chunks"][0]["page"] >= 3
    assert any(t["term"] == "rsa" for t in detail["terms"]) and "mu" in detail
    ch = client.get(f"/api/chunks/{detail['chunks'][0]['id']}").json()
    assert ch["material_id"] == j["material_id"] and ch["text"]


def test_probe_matches_engine_and_names_titles(client, tmp_path):
    upload(client, pf.with_toc(tmp_path / "crypto.pdf"))
    rt = client.rt
    rsa = int(next(i for i, t in zip(rt.snapshot.section_ids, rt.snapshot.titles) if t == "RSA"))
    got = client.post("/api/probe", json={"text": RSA_POST, "active": [rsa]}).json()
    want = decision_to_json(rt.engine.evaluate(Post(RSA_POST), ProgressState(picked=frozenset({rsa}))))
    assert got["decision"] == want
    assert got["section"]["title"] == "RSA" and got["section"]["material_id"]


def test_feed_cards_return_the_reader_target_for_the_winning_title(client, tmp_path):
    book = upload(client, pf.with_toc(tmp_path / "crypto.pdf"))
    r = client.post("/api/probe/cards", json={"titles": ["", RSA_POST]})
    assert r.status_code == 200
    answer = r.json()
    assert answer["item"] == 1
    section = answer["section"]
    chunk = client.get(f"/api/chunks/{answer['decision']['chunk_id']}").json()
    assert section["title"] == "RSA"
    assert chunk["material_id"] == section["material_id"] == book["material_id"]
    assert chunk["page"] == section["page"] and chunk["text"] == section["chunk_text"]


def test_probe_with_params_override_does_not_persist(client, tmp_path):
    upload(client, pf.with_toc(tmp_path / "crypto.pdf"))
    before = client.get("/api/params").json()["z_min"]
    r = client.post("/api/probe", json={"text": RSA_POST, "params": {"z_min": 1000, "z_min_term": 1000}}).json()
    assert r["decision"]["action"] == "wait"
    assert client.get("/api/params").json()["z_min"] == before != 1000


def test_active_state_roundtrip(client, tmp_path):
    upload(client, pf.with_toc(tmp_path / "crypto.pdf"))
    assert client.put("/api/state/active", json={"ids": [2, 3]}).status_code == 200
    assert client.get("/api/state/active").json()["ids"] == [2, 3]


def test_params_put_rejects_unknown_key(client):
    assert client.put("/api/params", json={"zmin": 3}).status_code == 422
    assert client.put("/api/params", json={"z_min": 3.0}).json()["z_min"] == 3.0


def test_probe_empty_library_is_wait_not_error(client):
    r = client.post("/api/probe", json={"text": "hello"})
    assert r.status_code == 200 and r.json()["decision"]["reason"] == "no_library"


def test_task_theory_links_to_another_material_in_the_same_subject(client, tmp_path, monkeypatch):
    from tests.golden.library.markup_fixture import write_fixture

    book, sheet = write_fixture(tmp_path / "pdfs")
    book_id = upload(client, book, subject="Linear Algebra")["material_id"]
    sheet_id = upload(client, sheet, subject="Linear Algebra")["material_id"]
    task = client.rt.db.execute("select id from task where material_id=? and label='Problem 1'", (sheet_id,)).fetchone()[0]
    original = client.rt.embedder.embed_queries
    queries = []

    def record(texts):
        queries.extend(texts)
        return original(texts)

    monkeypatch.setattr(client.rt.embedder, "embed_queries", record)
    response = client.get(f"/api/tasks/{task}/theory")
    assert response.status_code == 200
    hits = response.json()["hits"]
    # the whole exercise, down to the next one (Exercise 2.1), not its first block (tests/unit/test_task_theory.py)
    assert queries == ["Find the determinant of the diagonal matrix diag(2, 3). "
                       "Before the worked example, see Problem 2 for a variation."]
    assert hits and all(hit["material_id"] == book_id for hit in hits)
    assert any(hit["section"] == "Determinants" and hit["page"] == 1 for hit in hits)
    assert client.get("/api/tasks/99999/theory").status_code == 404


def test_search_finds_fragments_with_where_they_are(client, tmp_path):
    upload(client, pf.with_toc(tmp_path / "crypto.pdf"), subject="Crypto")
    # the factory's chapters share their body text; only the title word differs
    r = client.get("/api/search", params={"q": "RSA"}).json()
    assert r["query"] == "RSA" and r["hits"]
    h = r["hits"][0]
    assert h["section"] == "RSA" and h["subject"] == "Crypto" and h["material"] and h["page"] >= 1
    assert h["chunk_id"] and h["material_id"] and -1 <= h["score"] <= 1 and h["snippet"]


def test_search_filters_by_subject_and_handles_empty(client, tmp_path):
    upload(client, pf.with_toc(tmp_path / "crypto.pdf"), subject="Crypto")
    assert client.get("/api/search", params={"q": "key", "subject": "Physics"}).json()["hits"] == []
    assert client.get("/api/search", params={"q": "   "}).json()["hits"] == []


def test_hub_page_is_always_revalidated_and_hashed_assets_are_cached(data_dir, monkeypatch, tmp_path):
    """Without this the browser kept an old index.html and ran the previous hub build after a rebuild (bugs.md)."""
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><script src='/assets/index-abc123.js'></script>", encoding="utf-8")
    (dist / "assets" / "index-abc123.js").write_text("console.log(1)", encoding="utf-8")
    monkeypatch.setattr("most.api.app.HUB_DIST", dist)
    with TestClient(create_app()) as c:
        page = c.get("/")
        assert page.status_code == 200 and "no-cache" in page.headers["cache-control"]
        asset = c.get("/assets/index-abc123.js")
        assert asset.status_code == 200 and "immutable" in asset.headers["cache-control"]


def test_a_done_chapter_is_never_shown_and_can_be_reopened(client, tmp_path):
    """Owner, 2026-12-11: each chapter is marked done by itself, in any order, with no cascade; a done chapter is banned
    from the engine at once; the mark can be taken back."""
    upload(client, pf.with_toc(tmp_path / "crypto.pdf"))
    sections = lambda: client.get("/api/library").json()["subjects"][0]["materials"][0]["sections"]  # noqa: E731
    rsa = next(s["id"] for s in sections() if s["title"] == "RSA")
    shown = lambda: (client.post("/api/probe", json={"text": RSA_POST}).json()["section"] or {}).get("title")  # noqa: E731
    assert shown() == "RSA"
    r = client.patch(f"/api/sections/{rsa}/status", json={"status": "done"})
    assert r.status_code == 200 and r.json() == {"id": rsa, "status": "done"}
    assert shown() != "RSA"
    assert {s["title"]: s["status"] for s in sections()} == {"Intro": "open", "RSA": "done", "Diffie-Hellman": "open"}
    client.patch(f"/api/sections/{rsa}/status", json={"status": "open"}).raise_for_status()
    assert shown() == "RSA"


def test_marking_an_unknown_chapter_is_404_and_a_bad_status_is_422(client):
    assert client.patch("/api/sections/999/status", json={"status": "done"}).status_code == 404
    assert client.patch("/api/sections/999/status", json={"status": "finished"}).status_code == 422


class FakeComment:
    """A comment role that answers at once (M8, TC.3)."""

    def __init__(self, answer="The post is about RSA keys; the chapter shows why the modulus is a product of primes."):
        self.answer, self.prompts = answer, []

    def chat(self, role, messages, **kw):
        self.prompts.append(messages)
        return self.answer

    def probe(self, role, timeout=None):
        return True, "running"


def commented_client(data_dir, monkeypatch, comment):
    monkeypatch.setenv("MOST_PROFILE", "fake")
    app = create_app(comment=comment)
    return TestClient(app)


def test_the_comment_comes_from_the_comment_role(data_dir, monkeypatch, tmp_path):
    fake = FakeComment()
    with commented_client(data_dir, monkeypatch, fake) as c:
        upload(c, pf.with_toc(tmp_path / "crypto.pdf"))
        answer = c.post("/api/probe", json={"text": RSA_POST}).json()
        sid, cid = answer["section"]["id"], answer["decision"]["chunk_id"]
        out = c.post("/api/comment", json={"text": RSA_POST, "section_id": sid, "chunk_id": cid}).json()
        assert out["source"] == "model" and out["text"] == fake.answer
        user = fake.prompts[0][1]["content"]
        assert RSA_POST in user and "RSA" in user
        assert c.get("/api/capabilities").json()["comment"] == "real"


def test_without_a_comment_role_the_overlay_keeps_its_quote(client, tmp_path):
    upload(client, pf.with_toc(tmp_path / "crypto.pdf"))
    sid = client.get("/api/library").json()["subjects"][0]["materials"][0]["sections"][1]["id"]
    out = client.post("/api/comment", json={"text": RSA_POST, "section_id": sid, "chunk_id": None}).json()
    assert out["source"] == "none" and out["reason"] == "no comment role"
    assert client.get("/api/capabilities").json()["comment"] == "stub"


def test_a_comment_needs_a_known_section_and_a_post(client):
    assert client.post("/api/comment", json={"text": RSA_POST, "section_id": 999999}).status_code == 404
    assert client.post("/api/comment", json={"text": "  ", "section_id": 1}).status_code == 422
