"""Crashes found by the deep test (docs/bugs.md #10-13, review B1-B4): the core must not fall over on a
half-finished ingest, on threads sharing the database, on a broken model server or on bad parameters."""
import dataclasses
import json
import math
import threading

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from most.config import EngineParams
from most.engine.pipeline import Engine
from most.engine.progress import ProgressState
from most.engine.recommend.base import ThresholdRecommender
from most.engine.snapshot import load_snapshot
from most.engine.types import Post
from most.library.ingest import ingest_pdf
from most.models.client import ModelClient, ModelError
from most.models.fake import FakeEmbedder
from most.store.db import open_db
from most.store.index import VectorIndex
from tests.unit import pdf_factory as pf
from tests.unit.engine_fixtures import make_snapshot
from tests.unit.test_models import profile


@pytest.fixture
def lib(tmp_path):
    db = open_db(tmp_path / "most.db")
    emb = FakeEmbedder()
    idx = VectorIndex(tmp_path, emb.model_id)
    ingest_pdf(pf.with_toc(tmp_path / "a.pdf"), "Crypto", db, emb, idx)
    return db, emb, idx


# ---------- #10 (B1): snapshot after an interrupted ingest ----------

def test_snapshot_ignores_chunks_whose_section_is_not_indexed_yet(lib):
    """embed_missing saved chunk_ids with a new book's chunks, the process died before rebuild_library."""
    db, emb, idx = lib
    mid = db.execute("select id from material").fetchone()[0]
    sid = db.execute("insert into section(material_id, title, page_from, page_to, ord, source) "
                     "values (?, 'New', 9, 9, 9, 'toc')", (mid,)).lastrowid
    cid = db.execute("insert into chunk(section_id, page, text, tokens) values (?, 9, 'new text', 2)", (sid,)).lastrowid
    db.commit()
    idx.save("chunk_ids", np.append(idx.load("chunk_ids"), cid))
    idx.save("chunks", np.vstack([idx.load("chunks"), emb.embed_docs(["new text"], ["New"])]))

    snap = load_snapshot(db, idx)
    assert snap.n == 3 and cid not in snap.chunk_ids.tolist()
    assert len(snap.chunk_ids) == len(snap.chunk_embs) == len(snap.chunk_section_idx) == len(snap.chunk_pages)


def test_snapshot_drops_sections_deleted_before_rebuild(lib):
    db, emb, idx = lib
    gone = db.execute("select id from section order by id").fetchone()[0]
    db.execute("delete from section where id = ?", (gone,))
    db.commit()

    snap = load_snapshot(db, idx)
    assert snap.n == 2 and gone not in snap.section_ids.tolist()
    assert len(snap.titles) == len(snap.mu) == len(snap.sigma) == len(snap.closed) == 2
    assert snap.chunk_section_idx.max() < 2
    d = Engine(snap, emb, ThresholdRecommender(), EngineParams()).evaluate(
        Post("RSA public key modulus product of two primes"), ProgressState())
    assert d.action in ("show", "wait")


# ---------- #11 (B2): threads share the runtime ----------

def test_runtime_survives_reads_writes_and_reload_from_many_threads(data_dir, tmp_path, monkeypatch):
    monkeypatch.setenv("MOST_PROFILE", "fake")
    from most.runtime import Runtime
    rt = Runtime.open()
    ingest_pdf(pf.with_toc(tmp_path / "a.pdf"), "Crypto", rt.db, rt.embedder, rt.index)
    rt.reload()
    errors: list[BaseException] = []
    go = threading.Barrier(12)

    def worker(k: int):
        go.wait()
        try:
            for i in range(60):
                if k % 4 == 0:
                    rt.reload()
                elif k % 4 == 1:
                    rt.set_picked(frozenset({i % 3 + 1}))
                elif k % 4 == 2:
                    rt.picked()
                    rt.db.execute("select count(*) from chunk").fetchone()
                else:
                    [dict(r) for r in rt.db.execute("select * from section")]
        except BaseException as e:  # noqa: BLE001 — collected and asserted below
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(k,)) for k in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []


# ---------- #12 (B3): what the model server sends back is checked ----------

def answering(payload, status=200, raw=None):
    def handler(request: httpx.Request):
        if raw is not None:
            return httpx.Response(status, text=raw)
        n = len(json.loads(request.content)["input"])
        body = json.dumps(payload(n) if callable(payload) else payload)  # NaN as a server writes it
        return httpx.Response(status, content=body.encode(), headers={"content-type": "application/json"})
    return ModelClient(profile(), http_client=httpx.Client(transport=httpx.MockTransport(handler)))


@pytest.mark.parametrize("client", [
    pytest.param(answering(None, raw="<html>502 Bad Gateway</html>"), id="html with 200"),
    pytest.param(answering({"error": "loading model"}), id="no data"),
    pytest.param(answering({"data": "nope"}), id="data not a list"),
    pytest.param(answering(lambda n: {"data": [{"index": 0, "embedding": [1.0, 0.0]}]}), id="fewer vectors than texts"),
    pytest.param(answering(lambda n: {"data": [{"index": i, "embedding": [1.0] * (2 + i)} for i in range(n)]}),
                 id="vectors of different length"),
    pytest.param(answering(lambda n: {"data": [{"index": i, "embedding": [math.nan, 1.0]} for i in range(n)]}),
                 id="NaN"),
    pytest.param(answering(lambda n: {"data": [{"index": i, "embedding": []} for i in range(n)]}), id="empty vector"),
    pytest.param(answering(lambda n: {"data": [{"index": i} for i in range(n)]}), id="no embedding"),
])
def test_bad_embedding_response_is_model_error(client):
    with pytest.raises(ModelError):
        client.embed_docs(["a", "b"], ["", ""])


def test_bad_chat_response_is_model_error():
    c = ModelClient(profile(), http_client=httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, json={"error": "busy"}))))
    with pytest.raises(ModelError):
        c.chat("comment", [{"role": "user", "content": "hi"}])


class OtherDim(FakeEmbedder):
    """The server now runs a model with other vectors under the same name."""

    def embed_queries(self, texts):
        return np.ones((len(texts), self.dim + 3), np.float32) / math.sqrt(self.dim + 3)


def test_query_of_other_dimension_waits_with_model_error():
    eng = Engine(make_snapshot(), OtherDim(), ThresholdRecommender(), EngineParams())
    d = eng.evaluate(Post("RSA public key modulus product of two primes"), ProgressState())
    assert (d.action, d.reason) == ("wait", "model_error")
    assert "dimension" in d.trace.rules[0].detail


def test_search_with_failing_model_server_is_503(data_dir, tmp_path, monkeypatch):
    monkeypatch.setenv("MOST_PROFILE", "fake")
    from most.api.app import create_app
    app = create_app()
    rt = app.state.rt
    ingest_pdf(pf.with_toc(tmp_path / "a.pdf"), "Crypto", rt.db, rt.embedder, rt.index)
    rt.reload()
    rt.embedder = OtherDim()
    with TestClient(app) as c:
        r = c.get("/api/search", params={"q": "public key"})
    assert r.status_code == 503 and "dimension" in r.json()["detail"]


# ---------- #13 (B4): parameters are checked ----------

@pytest.mark.parametrize("bad", [
    {"tau_s": 0.0}, {"tau_s": -1.0}, {"max_query_words": 5.5}, {"max_query_words": -1}, {"max_query_words": 0},
    {"z_min": "oops"}, {"z_min": math.nan}, {"z_min": math.inf}, {"sigma_floor": 0.0}, {"lam": -0.1},
    {"w_min": 1.5}, {"w_mid": -0.1}, {"short_words": 2.5}, {"small_library": True},
])
def test_bad_params_are_refused(bad):
    with pytest.raises(ValueError):
        dataclasses.replace(EngineParams(), **bad)


def test_ints_are_accepted_for_float_params():
    p = dataclasses.replace(EngineParams(), z_min=3, tau_s=60)
    assert p.z_min == 3.0 and isinstance(p.z_min, float) and p.tau_s == 60.0


@pytest.fixture
def api(data_dir, monkeypatch):
    monkeypatch.setenv("MOST_PROFILE", "fake")
    from most.api.app import create_app
    with TestClient(create_app()) as c:
        yield c


def test_put_bad_params_is_422_and_keeps_the_server_working(api):
    before = api.get("/api/params").json()
    r = api.put("/api/params", json={"z_min": "oops"})
    assert r.status_code == 422
    assert api.get("/api/params").json() == before
    assert api.post("/api/probe", json={"text": "public key modulus"}).status_code == 200


@pytest.mark.parametrize("bad", [{"max_query_words": 5.5}, {"max_query_words": -1}, {"tau_s": 0}])
def test_probe_with_bad_params_is_422(api, bad):
    assert api.post("/api/probe", json={"text": "public key modulus", "params": bad}).status_code == 422
