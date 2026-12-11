from contextlib import closing

import pymupdf
import pytest

from most.library.homework import extract_tasks, read_homework_pages
from most.library.ingest import ingest_pdf
from most.library.markup_preview import build_section_context
from most.models.fake import FakeEmbedder
from most.store.db import open_db
from most.store.index import VectorIndex
from tests.golden.library.markup_fixture import load_cases, write_fixture


@pytest.fixture(scope="module")
def acceptance_library(tmp_path_factory):
    root = tmp_path_factory.mktemp("markup-acceptance")
    textbook, worksheet = write_fixture(root)
    embedder = FakeEmbedder()
    index = VectorIndex(root, embedder.model_id)
    with closing(open_db(root / "most.db")) as db:
        book_id, worksheet_id = [
            ingest_pdf(path, "Linear Algebra", db, embedder, index) for path in (textbook, worksheet)
        ]
        yield db, book_id, worksheet_id, worksheet


def test_textbook_fixture_ingests_and_exposes_all_four_markup_contexts(acceptance_library):
    db, book_id, _, _ = acceptance_library
    expected = load_cases()["textbook"]["sections"]
    assert db.execute("select status from material where id = ?", (book_id,)).fetchone()[0] == "ready"
    sections = db.execute(
        "select id, title, page_from from section where material_id = ? order by ord", (book_id,)
    ).fetchall()
    assert [(row["title"], row["page_from"]) for row in sections] == [
        (case["title"], page) for page, case in enumerate(expected, start=1)
    ]

    titles = {case["title"] for case in expected}
    for row, case in zip(sections, expected, strict=True):
        context = build_section_context(db, row["id"])
        assert case["text"] in " ".join(context.text.split())
        assert set(context.allowed_titles) == titles - {case["title"]}
        assert set(case["prerequisites"]) <= set(context.allowed_titles)
        assert case["facts"] and case["key_terms"]


def test_worksheet_pdf_detects_split_and_multiple_headings_but_ignores_references(acceptance_library):
    db, _, worksheet_id, worksheet = acceptance_library
    expected = load_cases()["worksheet"]["tasks"]
    sections = dict(db.execute("select page_from, id from section where material_id = ?", (worksheet_id,)))

    with pymupdf.open(worksheet) as doc:
        tasks = extract_tasks(read_homework_pages(doc, section_by_page=sections))

        assert [(task.label, task.page, task.section_id) for task in tasks] == [
            (case["label"], case["page"], sections[case["page"]]) for case in expected
        ]
        for task, case in zip(tasks, expected, strict=True):
            assert task.bbox is not None
            x0, y0, x1, y1 = task.bbox
            assert x0 == pytest.approx(72)
            assert x0 < x1 <= doc[task.page - 1].rect.width
            assert min(case["heading_y"]) - 15 <= y0 <= min(case["heading_y"])
            assert max(case["heading_y"]) <= y1 <= max(case["heading_y"]) + 10


def test_markup_context_carries_the_section_path(tmp_path):
    from tests.unit import pdf_factory as pf
    db = open_db(tmp_path / "most.db")
    emb = FakeEmbedder()
    ingest_pdf(pf.nested_script(tmp_path / "s.pdf"), "Operating Systems", db, emb, VectorIndex(tmp_path, emb.model_id))
    sid = db.execute("select id from section where title = 'Definition'").fetchone()[0]
    assert build_section_context(db, sid).path == "Grundlagen › Rechensysteme"
