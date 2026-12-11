import json
import time
from contextlib import closing
from threading import Event

import pymupdf
from fastapi.testclient import TestClient

from most.api.app import create_app
from tests.golden.library.markup_fixture import load_cases, write_fixture
from tests.unit.test_api import upload



def _style(messages):
    """The answer to the style prompt: a job ends by describing how the subject is studied (owner, 2026-12-11)."""
    if "how this subject is studied" in messages[0]["content"]:
        return json.dumps({"style": "Careful step-by-step practice with worked examples."})
    return None

def _finished(client, job_id):
    for _ in range(100):
        response = client.get(f"/api/markup/jobs/{job_id}")
        assert response.status_code == 200
        job = response.json()
        if job["state"] == "done":
            return job
        time.sleep(0.02)
    raise AssertionError("Markup job did not finish")


def test_upload_markup_repeat_preserves_manual_term_and_task(data_dir, tmp_path, monkeypatch):
    monkeypatch.setenv("MOST_PROFILE", "fake")
    _, sheet = write_fixture(tmp_path / "pdfs")
    case = load_cases()["remarkup"]

    class Setup:
        response = case["first"]

        def chat(self, role, messages, *, temperature):
            if _style(messages):  # the subject's description after a job (library/vibe.py) is not counted
                return _style(messages)
            return json.dumps({**self.response, "prereq_titles": []})

    setup = Setup()
    app = create_app(setup=setup)
    with closing(app.state.rt.db), TestClient(app) as client:
        job = upload(client, sheet)
        material = job["material_id"]
        first = _finished(client, job["markup_job_id"])
        assert (first["done"], first["failed"]) == (2, 0)
        sid = first["sections"][0]["section_id"]
        markup = client.get(f"/api/sections/{sid}").json()["markup"]
        term = next(term for term in markup["terms"] if term["term"] == case["user_term"]["original"])
        task = next(task for task in markup["tasks"] if task["label"] == "Problem 1")
        assert client.patch(f"/api/terms/{term['id']}", json={"term": "nonzero eigenvector", "weight": 0.85}).status_code == 200
        assert client.patch(f"/api/tasks/{task['id']}", json={"status": "done"}).status_code == 200

        setup.response = case["second"]
        again = client.post(f"/api/materials/{material}/markup", json={"force": True}).json()
        _finished(client, again["job_id"])
        markup = client.get(f"/api/sections/{sid}").json()["markup"]
        assert markup["summary"] == case["second"]["summary"]
        assert [row["term"] for row in markup["terms"]].count("nonzero eigenvector") == 1
        assert next(row for row in markup["terms"] if row["id"] == term["id"])["weight"] == 0.85
        assert "eigenvector" not in {row["term"] for row in markup["terms"]}
        repeated_tasks = [row for row in markup["tasks"] if row["label"] == task["label"]]
        assert [(row["id"], row["status"]) for row in repeated_tasks] == [(task["id"], "done")]


def test_restart_resumes_only_incomplete_sections(data_dir, tmp_path, monkeypatch):
    monkeypatch.setenv("MOST_PROFILE", "fake")
    _, sheet = write_fixture(tmp_path / "pdfs")
    app = create_app()
    with closing(app.state.rt.db) as db, TestClient(app) as client:
        material = upload(client, sheet)["material_id"]
        rows = db.execute("select id from section where material_id=? order by ord", (material,)).fetchall()
        complete, pending = (row[0] for row in rows)
        with db:
            db.execute("update section set summary='Already saved.',markup='done' where id=?", (complete,))
            job_id = db.execute("insert into job(kind,target_id,step) values('markup',?,'working')", (material,)).lastrowid
            db.executemany("insert into markup_job_section(job_id,section_id,state) values(?,?,?)",
                           [(job_id, complete, "done"), (job_id, pending, "working")])

    calls = []

    class Setup:
        def chat(self, role, messages, *, temperature):
            if _style(messages):  # the subject's description after a job (library/vibe.py) is not counted
                return _style(messages)
            calls.append(messages[-1]["content"])
            return json.dumps({**load_cases()["remarkup"]["first"], "prereq_titles": []})

    restarted = create_app(setup=Setup())
    with closing(restarted.state.rt.db), TestClient(restarted) as client:
        job = _finished(client, job_id)
        assert (job["done"], job["failed"]) == (2, 0)
        assert len(calls) == 1 and "Projection Practice" in calls[0]
        assert client.get(f"/api/sections/{complete}").json()["markup"]["summary"] == "Already saved."


def test_cancel_drops_inflight_section_and_duplicate_start_returns_same_job(data_dir, tmp_path, monkeypatch):
    monkeypatch.setenv("MOST_PROFILE", "fake")
    _, sheet = write_fixture(tmp_path / "pdfs")
    started, release = Event(), Event()
    calls = []

    class Setup:
        def chat(self, role, messages, *, temperature):
            if _style(messages):  # the subject's description after a job (library/vibe.py) is not counted
                return _style(messages)
            calls.append(role)
            started.set()
            assert release.wait(5)
            return json.dumps({**load_cases()["remarkup"]["first"], "prereq_titles": []})

    app = create_app(setup=Setup())
    with closing(app.state.rt.db) as db, TestClient(app) as client:
        upload_result = upload(client, sheet)
        material, job = upload_result["material_id"], upload_result["markup_job_id"]
        try:
            assert started.wait(5)
            assert client.post(f"/api/materials/{material}/markup").json()["job_id"] == job
            result = client.post(f"/api/markup/jobs/{job}/cancel").json()
            assert result["state"] == "cancelled"
        finally:
            release.set()
    assert calls == ["setup"]
    reopened = create_app()
    with closing(reopened.state.rt.db) as db:
        assert db.execute("select count(*) from section where markup='done'").fetchone()[0] == 0


def test_subject_markup_keeps_manually_edited_vibe_and_answers(data_dir, tmp_path, monkeypatch):
    monkeypatch.setenv("MOST_PROFILE", "fake")
    _, sheet = write_fixture(tmp_path / "pdfs")

    class Setup:
        def chat(self, role, messages, *, temperature):
            if _style(messages):  # the subject's description after a job (library/vibe.py) is not counted
                return _style(messages)
            if "a student's study plan" in messages[0]["content"]:
                return json.dumps({"vibe": "heavy", "clarifying_questions": ["Which section is next?"]})
            return json.dumps({**load_cases()["remarkup"]["first"], "prereq_titles": []})

    app = create_app(setup=Setup())
    with closing(app.state.rt.db), TestClient(app) as client:
        _finished(client, upload(client, sheet)["markup_job_id"])
        subject = client.get("/api/library").json()["subjects"][0]["id"]
        path = f"/api/subjects/{subject}/markup"
        assert client.patch(path, json={"plan_text": "Review eigenvectors.", "vibe": "light"}).status_code == 200
        first = client.post(path).json()
        question = first["questions"][0]["id"]
        assert client.patch(f"/api/markup/questions/{question}", json={"answer": "Diagonalization."}).status_code == 200
        repeated = client.post(path).json()
        assert repeated["vibe"] == "light"
        assert repeated["questions"] == [{"id": question, "question": "Which section is next?", "answer": "Diagonalization."}]


def test_task_on_a_shared_page_goes_to_the_last_section(data_dir, tmp_path, monkeypatch):
    monkeypatch.setenv("MOST_PROFILE", "fake")
    path = tmp_path / "shared-page.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((72, 90), "Problem 1: Explain the role of the characteristic polynomial in computing eigenvalues.")
        pdf.set_toc([[1, "First Section", 1], [1, "Second Section", 1]])
        pdf.save(path)

    app = create_app()
    with closing(app.state.rt.db) as db, TestClient(app) as client:
        material = upload(client, path)["material_id"]
        rows = db.execute("select id from section where material_id=? order by ord", (material,)).fetchall()
        assert len(rows) == 2
        assert tuple(db.execute("select section_id,page,label from task").fetchone()) == (rows[1][0], 1, "Problem 1")


def test_retry_runs_only_failed_sections_when_index_refresh_is_deferred(data_dir, tmp_path, monkeypatch):
    monkeypatch.setenv("MOST_PROFILE", "fake")
    monkeypatch.setattr("most.library.markup_service.refresh_library", lambda *args: False)
    _, sheet = write_fixture(tmp_path / "pdfs")
    calls = []

    class Setup:
        def chat(self, role, messages, *, temperature):
            if _style(messages):  # the subject's description after a job (library/vibe.py) is not counted
                return _style(messages)
            failing = '"title": "Projection Practice"' in messages[-1]["content"]
            calls.append(failing)
            if failing and calls.count(True) <= 2:
                return "{broken"
            return json.dumps({**load_cases()["remarkup"]["first"], "prereq_titles": []})

    app = create_app(setup=Setup())
    with closing(app.state.rt.db), TestClient(app) as client:
        first_id = upload(client, sheet)["markup_job_id"]
        first = _finished(client, first_id)
        assert (first["done"], first["failed"]) == (1, 1)
        retried = client.post(f"/api/markup/jobs/{first_id}/retry")
        assert retried.status_code == 202
        retry = _finished(client, retried.json()["job_id"])
        assert (retry["done"], retry["total"]) == (1, 1)
        assert calls == [False, True, True, True]
        assert client.post("/api/library/refresh").json() == {"refreshed": False}
        assert client.get(f"/api/sections/{retry['sections'][0]['section_id']}").json()["markup"]["state"] == "done"


def test_markup_queue_skips_service_sections_without_chunks(data_dir, tmp_path, monkeypatch):
    """Index, Contents, Chapter Review... have no chunks: queueing them only produces errors (R3c)."""
    from tests.unit import pdf_factory as pf
    monkeypatch.setenv("MOST_PROFILE", "fake")
    book = pf.with_toc(tmp_path / "book.pdf", chapters=(("Contents", 1), ("RSA", 2), ("Chapter Review", 1),
                                                        ("Diffie-Hellman", 2), ("Index", 1)))
    asked = []

    class Setup:
        def chat(self, role, messages, *, temperature):
            if _style(messages):  # the subject's description after a job (library/vibe.py) is not counted
                return _style(messages)
            asked.append(json.loads(messages[-1]["content"].split("\n\nSource text:")[0])["title"])
            return json.dumps({"summary": "A section about keys.", "terms": ["key", "modulus", "prime", "cipher", "exponent"],
                               "topics": ["keys"], "skills": [], "prereq_titles": []})

    app = create_app(setup=Setup())
    with closing(app.state.rt.db), TestClient(app) as client:
        job = upload(client, book)
        done = _finished(client, job["markup_job_id"])
        assert (done["total"], done["done"], done["failed"]) == (2, 2, 0)
        assert sorted(asked) == ["Diffie-Hellman", "RSA"]


def test_patch_section_kind_overrides_the_service_rule(data_dir, tmp_path, monkeypatch):
    """A2: the hub can bring a service section back or hide a content one; null returns to the title rule."""
    from tests.unit import pdf_factory as pf
    monkeypatch.setenv("MOST_PROFILE", "fake")
    book = pf.with_toc(tmp_path / "book.pdf", chapters=(("Contents", 1), ("RSA", 2), ("Chapter Review", 1),
                                                        ("Diffie-Hellman", 2), ("Index", 1)))
    app = create_app()
    with closing(app.state.rt.db), TestClient(app) as client:
        upload(client, book)
        secs = {s["title"]: s for s in client.get("/api/library").json()["subjects"][0]["materials"][0]["sections"]}
        assert secs["Chapter Review"]["service"] is True and secs["RSA"]["service"] is False
        review, rsa = secs["Chapter Review"]["id"], secs["RSA"]["id"]
        got = client.get(f"/api/sections/{review}").json()
        assert (got["kind"], got["service"], got["chunks"]) == (None, True, [])

        r = client.patch(f"/api/sections/{review}", json={"kind": "content"})
        assert r.status_code == 200 and r.json() == {"id": review, "kind": "content", "service": False, "refreshed": True}
        got = client.get(f"/api/sections/{review}").json()
        assert got["kind"] == "content" and got["chunks"] and got["mu"] is not None
        hits = client.get("/api/search", params={"q": "Chapter Review", "k": 50}).json()
        assert "Chapter Review" in {h["section"] for h in hits["hits"]}

        assert client.patch(f"/api/sections/{rsa}", json={"kind": "service"}).json()["service"] is True
        assert client.get(f"/api/sections/{rsa}").json()["chunks"] == []
        assert client.patch(f"/api/sections/{rsa}", json={"kind": None}).json()["service"] is False
        assert client.get(f"/api/sections/{rsa}").json()["chunks"]

        assert client.patch(f"/api/sections/{rsa}", json={"kind": "appendix"}).status_code == 422
        assert client.patch("/api/sections/9999", json={"kind": "service"}).status_code == 404


def test_graph_endpoint_gives_sections_and_every_kind_of_edge(data_dir, tmp_path, monkeypatch):
    """The hub's Graph screen: nodes are sections (service ones flagged), edges are embed/prereq/same_method."""
    from tests.unit import pdf_factory as pf
    monkeypatch.setenv("MOST_PROFILE", "fake")
    book = pf.with_toc(tmp_path / "book.pdf", chapters=(("Contents", 1), ("RSA", 2), ("Diffie-Hellman", 2),
                                                        ("Elliptic Curves", 2), ("Index", 1)))
    other = pf.with_toc(tmp_path / "other.pdf", chapters=(("Fourier Series", 2), ("Signals", 2)))
    app = create_app()
    with closing(app.state.rt.db), TestClient(app) as client:
        mid = upload(client, book)["material_id"]
        upload(client, other, subject="Signals")
        db = app.state.rt.db
        ids = {t: i for i, t in db.execute("select id, title from section")}
        db.execute("delete from edge_sim where b in (?,?) or a in (?,?)",
                   (ids["Fourier Series"], ids["Signals"], ids["Fourier Series"], ids["Signals"]))
        db.execute("insert into edge_sim values (?, ?, 'embed', 0.8)", (ids["Fourier Series"], ids["RSA"]))
        db.execute("insert into edge_sim values (?, ?, 'same_method', 1)", (ids["Fourier Series"], ids["Signals"]))
        db.execute("insert into edge_sim(a, b, kind, weight) values (?, ?, 'prereq', 1)", (ids["Diffie-Hellman"], ids["RSA"]))
        db.execute("update section set summary = 'Keys from prime factors.', markup = 'done' where id = ?", (ids["RSA"],))
        db.commit()

        g = client.get("/api/graph", params={"material": mid}).json()
        nodes = {n["title"]: n for n in g["nodes"]}
        assert set(nodes) == {"Contents", "RSA", "Diffie-Hellman", "Elliptic Curves", "Index"}
        assert nodes["Index"]["service"] is True and nodes["RSA"]["service"] is False
        assert nodes["RSA"]["markup"] is True and nodes["Diffie-Hellman"]["markup"] is False
        assert nodes["RSA"]["page_from"] == 2 and nodes["RSA"]["material_id"] == mid
        kinds = {e["kind"] for e in g["edges"]}
        assert "prereq" in kinds and "embed" in kinds
        assert {"a": ids["Diffie-Hellman"], "b": ids["RSA"], "kind": "prereq", "weight": 1.0} in g["edges"]
        node_ids = {n["id"] for n in g["nodes"]}
        assert all(e["a"] in node_ids and e["b"] in node_ids for e in g["edges"])

        everything = client.get("/api/graph").json()
        assert len(everything["nodes"]) == 7
        assert client.get("/api/graph", params={"material": 999}).json() == {"nodes": [], "edges": []}
        expanded = client.get("/api/graph", params={"material": mid, "related": True}).json()
        assert {n["title"] for n in expanded["nodes"]} == set(nodes) | {"Fourier Series"}
        assert {"a": ids["Fourier Series"], "b": ids["RSA"], "kind": "embed", "weight": 0.8} in expanded["edges"]
        assert all(e["a"] in node_ids or e["b"] in node_ids for e in expanded["edges"])


def test_markup_keeps_sections_in_flight_as_the_setup_role_allows(data_dir, tmp_path, monkeypatch):
    """Approach 4: with parallel = 2 the two sections of the sheet go to the model at the same time."""
    from dataclasses import replace
    from threading import Barrier

    from most.config import RoleCfg

    monkeypatch.setenv("MOST_PROFILE", "fake")
    _, sheet = write_fixture(tmp_path / "pdfs")
    case = load_cases()["remarkup"]
    together = Barrier(2, timeout=5)  # broken, and the sections fail, unless both calls are in flight

    class Setup:
        def chat(self, role, messages, *, temperature):
            if _style(messages):  # the subject's description after a job (library/vibe.py) is not counted
                return _style(messages)
            together.wait()
            return json.dumps({**case["first"], "prereq_titles": []})

    app = create_app(setup=Setup())
    rt = app.state.rt
    rt.cfg = replace(rt.cfg, profile=replace(rt.cfg.profile, roles={
        **rt.cfg.profile.roles, "setup": RoleCfg(model="test-setup", parallel=2)}))
    with closing(rt.db), TestClient(app) as client:
        job = upload(client, sheet)
        done = _finished(client, job["markup_job_id"])
        assert (done["done"], done["failed"]) == (2, 0)


def test_a_finished_job_describes_how_the_subject_is_studied_once(data_dir, tmp_path, monkeypatch):
    monkeypatch.setenv("MOST_PROFILE", "fake")
    _, sheet = write_fixture(tmp_path / "pdfs")
    described = []

    class Setup:
        def chat(self, role, messages, *, temperature):
            if _style(messages):
                described.append(json.loads(messages[-1]["content"].split("\n\nSource text:\n")[0])["subject"])
                return _style(messages)
            return json.dumps({**load_cases()["remarkup"]["first"], "prereq_titles": []})

    app = create_app(setup=Setup())
    with closing(app.state.rt.db), TestClient(app) as client:
        job = upload(client, sheet)
        _finished(client, job["markup_job_id"])
        sid = client.get("/api/library").json()["subjects"][0]["id"]
        subject = client.get(f"/api/subjects/{sid}/markup").json()
        assert (subject["vibe_text"], subject["vibe_source"]) == (
            "Careful step-by-step practice with worked examples.", "model")
        assert sid in app.state.rt.index.load("vibe_ids").tolist()          # embedded by the job's refresh
        again = client.post(f"/api/materials/{job['material_id']}/markup", json={"force": True}).json()
        _finished(client, again["job_id"])
        assert len(described) == 1                                          # once; a new one is asked for in the hub
