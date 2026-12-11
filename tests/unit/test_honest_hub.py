"""The hub tells the truth about the model servers (owner, 2026-12-11): a role is "real" only while its server
answers with the role's model; otherwise a plain sentence with how to start it, and its buttons are off."""
import json
from contextlib import closing

import httpx
import pytest
from fastapi.testclient import TestClient

from most.api.app import create_app
from most.config import Profile, RoleCfg
from most.models.client import ModelClient, ModelError
from tests.unit import pdf_factory
from tests.unit.test_api import upload


class Setup:
    """A markup client whose server answers (or not) like ModelClient.probe."""

    def __init__(self, running):
        self.running, self.asked = running, 0

    def probe(self, role, timeout=None):
        return (True, "running") if self.running else (False, "not answering at http://127.0.0.1:13308/v1")

    def serves(self, role):
        return self.probe(role)[0]

    def chat(self, role, messages, *, temperature):
        self.asked += 1
        return json.dumps({"summary": "s", "terms": ["a1", "b2", "c3", "d4", "e5"], "topics": [], "skills": [],
                           "prereq_titles": []})


@pytest.fixture
def hub(data_dir, monkeypatch):
    monkeypatch.setenv("MOST_PROFILE", "fake")

    def make(setup):
        app = create_app(setup=setup)
        return app, TestClient(app)
    return make


def test_probe_tells_a_server_that_is_down_from_one_with_another_model():
    prof = Profile("p", "http://srv/v1", "k", {"setup": RoleCfg(model="qwen3.8-27b", timeout_s=1)})

    def with_models(ids):
        return ModelClient(prof, http_client=httpx.Client(transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json={"data": [{"id": i} for i in ids]}))))

    def down(request):
        raise httpx.ConnectError("refused")
    assert with_models(["qwen3.8-27b"]).probe("setup") == (True, "running")
    ok, detail = with_models(["gpt-oss-20b-mxfp4"]).probe("setup")
    assert not ok and "gpt-oss-20b-mxfp4" in detail and "qwen3.8-27b" in detail
    ok, detail = ModelClient(prof, http_client=httpx.Client(transport=httpx.MockTransport(down))).probe("setup")
    assert not ok and "not answering" in detail
    assert ModelClient(prof).probe("vibe") == (False, "not in this profile")


def test_status_and_footer_say_the_markup_server_is_down_and_markup_does_not_start(hub, tmp_path):
    app, client = hub(Setup(running=False))
    with closing(app.state.rt.db), client:
        status = client.get("/api/status").json()
        assert status["setup"]["configured"] and not status["setup"]["ok"]
        assert "not answering" in status["setup"]["detail"]
        assert status["embed"]["ok"]                                       # the fake embedder always answers
        assert client.get("/api/capabilities").json()["markup"] == "offline"
        job = upload(client, pdf_factory.with_toc(tmp_path / "crypto.pdf"))
        assert job["markup_job_id"] is None                                # not queued to fail section by section
        r = client.post(f"/api/materials/{job['material_id']}/markup", json={})
        assert r.status_code == 503 and "not running" in r.json()["detail"]


def test_with_the_server_up_markup_is_real(hub, tmp_path):
    app, client = hub(Setup(running=True))
    with closing(app.state.rt.db), client:
        assert client.get("/api/status").json()["setup"]["ok"]
        assert client.get("/api/capabilities").json()["markup"] == "real"
        assert upload(client, pdf_factory.with_toc(tmp_path / "crypto.pdf"))["markup_job_id"] is not None


def test_without_a_markup_role_status_says_so_and_the_footer_says_stub(hub):
    app, client = hub(None)
    with closing(app.state.rt.db), client:
        assert client.get("/api/status").json()["setup"] == {
            "role": "setup", "configured": False, "ok": False, "model": "", "detail": "not in this profile", "start": ""}
        assert client.get("/api/capabilities").json()["markup"] == "stub"


def test_search_without_the_embedding_server_explains_itself(hub, tmp_path):
    app, client = hub(None)
    with closing(app.state.rt.db), client:
        upload(client, pdf_factory.with_toc(tmp_path / "crypto.pdf"))

        def down(texts):
            raise ModelError("embed: cannot reach http://127.0.0.1:13307/v1/embeddings")
        app.state.rt.embedder.embed_queries = down
        r = client.get("/api/search", params={"q": "public key"})
        assert r.status_code == 503 and r.json()["detail"].startswith("Search needs the embedding server")


def test_a_homework_sheet_is_marked_at_upload(hub, tmp_path):
    app, client = hub(None)
    with closing(app.state.rt.db), client:
        with open(pdf_factory.with_toc(tmp_path / "sheet.pdf"), "rb") as f:
            r = client.post("/api/materials", files={"file": ("sheet.pdf", f, "application/pdf")},
                            data={"subject": "Crypto", "homework": "true"})
        for _ in range(200):
            j = client.get(f"/api/jobs/{r.json()['job_id']}").json()
            if j["state"] != "running":
                break
        assert app.state.rt.db.execute("select homework from material").fetchone()[0] == 1
