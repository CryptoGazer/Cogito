import json
from unittest.mock import patch

import httpx
import pytest

from most.library.markup import MarkupError
from most.library.markup_preview import build_section_context, main
from most.models.client import ModelClient
from most.store.db import open_db
from tests.unit.test_markup import SECTION_RESPONSE


@pytest.fixture
def library(tmp_path):
    path = tmp_path / "library.db"
    db = open_db(path)
    with db:
        db.execute("insert into subject(id, name) values (1, 'Linear Algebra')")
        db.executemany(
            "insert into material(id, subject_id, kind, path, title) values (?, 1, 'pdf', ?, ?)",
            [(1, "algebra.pdf", "Algebra"), (2, "other.pdf", "Other")],
        )
        db.executemany(
            "insert into section(id, material_id, title, page_from, page_to, ord, source) "
            "values (?, ?, ?, 1, 1, ?, 'toc')",
            [
                (1, 1, "Determinants", 0), (2, 1, "Eigenvalues", 1), (3, 1, "Exercises", 2),
                (4, 1, "Diagonalization", 3), (5, 1, "Exercises", 4), (6, 2, "Other chapter", 0),
            ],
        )
        db.executemany(
            "insert into chunk(id, section_id, page, text, tokens) values (?, ?, 1, ?, 5)",
            [
                (2, 2, "Find the null space."),
                (1, 2, "Solve the characteristic equation."),
                (3, 6, "Unrelated material."),
            ],
        )
    try:
        yield path, db
    finally:
        db.close()


def test_context_reads_section_text_in_order_and_limits_titles_to_its_material(library):
    _, db = library

    context = build_section_context(db, 2)

    assert context.text == "Solve the characteristic equation.\n\nFind the null space."
    assert context.nearby_titles == ("Determinants", "Exercises", "Diagonalization")
    assert context.allowed_titles == ("Determinants", "Diagonalization")


@pytest.mark.parametrize(("section_id", "error"), [(99, "was not found"), (4, "has no text")])
def test_context_rejects_missing_or_empty_section(library, section_id, error):
    _, db = library
    with pytest.raises(MarkupError, match=error):
        build_section_context(db, section_id)


def test_preview_prints_markup_without_changing_database(library, capsys):
    path, db = library
    calls = []

    def reply(request):
        calls.append(request)
        answer = "{broken" if len(calls) == 1 else json.dumps(SECTION_RESPONSE)
        return httpx.Response(200, json={
            "choices": [{"message": {"content": f"<think>Reasoning.</think>{answer}"}, "finish_reason": "stop"}],
        })

    with httpx.Client(transport=httpx.MockTransport(reply)) as mock_http:
        with patch("most.library.markup_preview.ModelClient", side_effect=lambda profile, _: ModelClient(profile, mock_http)):
            assert main(["--db", str(path), "--section", "2", "--profile", "mac-m2-library"]) == 0

    output = capsys.readouterr()
    assert json.loads(output.out) == {**SECTION_RESPONSE, "overview": False}  # #72: no field in the answer, not an overview
    assert output.err == ""
    assert len(calls) == 2
    assert all(request.url.path == "/v1/chat/completions" and request.url.port == 13308 for request in calls)
    assert "Invalid JSON" in json.loads(calls[1].content)["messages"][-1]["content"]
    assert tuple(db.execute("select summary, markup from section where id = 2").fetchone()) == ("", "none")


@pytest.mark.parametrize("finish_reason", ["length", "offline"])
def test_preview_reports_client_failure_without_partial_json(library, capsys, finish_reason):
    path, _ = library
    calls = []

    def reply(request):
        calls.append(request)
        if finish_reason == "offline":
            raise httpx.ConnectError("unavailable", request=request)
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "{partial"}, "finish_reason": finish_reason}],
        })

    with httpx.Client(transport=httpx.MockTransport(reply)) as mock_http:
        with patch("most.library.markup_preview.ModelClient", side_effect=lambda profile, _: ModelClient(profile, mock_http)):
            assert main(["--db", str(path), "--section", "2", "--profile", "mac-m2-library"]) == 1

    output = capsys.readouterr()
    assert output.out == ""
    assert ("truncated" if finish_reason == "length" else "cannot reach") in output.err
    assert len(calls) == 1
