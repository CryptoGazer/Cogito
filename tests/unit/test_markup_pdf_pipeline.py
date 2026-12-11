import json
from contextlib import closing

import httpx
import pymupdf
from fastapi.testclient import TestClient

from most.api.app import create_app
from most.config import load_config
from most.library.homework import extract_tasks, read_homework_pages
from most.library.markup import markup_section
from most.library.markup_jobs import run_markup_job
from most.library.markup_preview import build_section_context
from most.models.client import ModelClient
from tests.golden.library.markup_fixture import load_cases, write_fixture
from tests.unit.test_api import upload


def test_offline_pdf_pipeline_uploads_reads_marks_up_and_retries_only_the_failed_section(
    tmp_path, data_dir, monkeypatch
):
    monkeypatch.setenv("MOST_PROFILE", "fake")
    textbook, worksheet = write_fixture(tmp_path / "pdfs")
    cases = load_cases()
    app = create_app()
    db = app.state.rt.db
    with closing(db), TestClient(app) as client:
        uploads = [upload(client, path, subject="Linear Algebra") for path in (textbook, worksheet)]
        assert [job["state"] for job in uploads] == ["done", "done"]
        materials = client.get("/api/library").json()["subjects"][0]["materials"]
        book, sheet = materials
        assert [item["id"] for item in materials] == [job["material_id"] for job in uploads]
        assert [item["status"] for item in materials] == ["ready", "ready"]
        ids = {section["title"]: section["id"] for section in book["sections"]}
        assert list(ids) == [case["title"] for case in cases["textbook"]["sections"]]

        problem_title = cases["remarkup"]["section"]
        problem_id = ids[problem_title]
        detail = client.get(f"/api/sections/{problem_id}").json()
        fragment = client.get(f"/api/chunks/{detail['chunks'][0]['id']}").json()
        assert fragment["section_id"] == problem_id
        assert fragment["material_id"] == book["id"] and fragment["page"] == 2
        assert detail["sigma"] > 0 and detail["terms"]
        query = {"q": "characteristic equation eigenvector null space", "subject": "Linear Algebra"}
        search_before = client.get("/api/search", params=query).json()
        assert any(hit["section"] == problem_title and hit["page"] == 2 for hit in search_before["hits"])

        pdf = client.get(f"/api/materials/{sheet['id']}/file")
        assert pdf.status_code == 200 and pdf.content == worksheet.read_bytes()
        sections = {section["page_from"]: section["id"] for section in sheet["sections"]}
        with pymupdf.open(stream=pdf.content, filetype="pdf") as doc:
            tasks = extract_tasks(read_homework_pages(doc, section_by_page=sections))
        assert [(task.label, task.page, task.section_id) for task in tasks] == [
            (case["label"], case["page"], sections[case["page"]]) for case in cases["worksheet"]["tasks"]
        ]

        source = {case["title"]: case for case in cases["textbook"]["sections"]}
        requests = []

        def fake_setup(request):
            assert request.url.path == "/v1/chat/completions"
            prompt = json.loads(request.content)["messages"][-1]["content"]
            header = prompt.split("\n\nSource text:\n", 1)[0].split("\n\n")[-1]
            title = json.loads(header)["title"]
            case = source[title]
            assert case["text"] in " ".join(prompt.split())
            requests.append(title)
            answer = "{broken" if title == problem_title and requests.count(title) <= 2 else json.dumps({
                "summary": " ".join(case["facts"]),
                "terms": case["key_terms"],
                "topics": [title],
                "skills": [],
                "prereq_titles": case["prerequisites"],
            })
            return httpx.Response(200, json={
                "choices": [{"message": {"content": answer}, "finish_reason": "stop"}],
            })

        results, updates, retry_updates = {}, [], []
        with httpx.Client(transport=httpx.MockTransport(fake_setup)) as transport:
            setup = ModelClient(load_config(profile="mac-m2-library").profile, transport)

            def process(section_id):
                results[section_id] = markup_section(setup, build_section_context(db, section_id))

            run_markup_job(ids.values(), active_section_ids={problem_id}, process=process, report=updates.append)
            assert set(results) == set(ids.values()) - {problem_id}
            failures = [update.section_id for update in updates if update.state == "error"]
            assert failures == [problem_id]
            assert (updates[-1].done, updates[-1].failed, updates[-1].total) == (3, 1, 4)
            run_markup_job(failures, process=process, report=retry_updates.append)

        assert requests == [problem_title, problem_title, *(title for title in ids if title != problem_title), problem_title]
        assert set(results) == set(ids.values())
        assert results[problem_id].prereq_titles == ("Determinants",)
        assert (retry_updates[-1].done, retry_updates[-1].failed, retry_updates[-1].total) == (1, 0, 1)
        assert client.get("/api/search", params=query).json() == search_before
