import json
import sqlite3
from contextlib import closing

from most.library.markup import parse_markup_json, validate_markup
from most.store.db import MIGRATIONS, SCHEMA_V1, open_db
from tests.golden.library.markup_fixture import load_cases


def _legacy_rows(db):
    return (
        tuple(db.execute("select id, title, summary, markup from section").fetchone()),
        tuple(db.execute("select id, section_id, term, weight, source from term").fetchone()),
        tuple(db.execute("select id, section_id, label, page, status, marked_by, done_at from task").fetchone()),
    )


def test_v2_upgrade_preserves_markup_and_manual_edits(tmp_path):
    path = tmp_path / "legacy.db"
    case = load_cases()["remarkup"]
    term, task = case["user_term"], case["user_task"]
    with closing(sqlite3.connect(path)) as old:
        old.executescript(SCHEMA_V1)
        old.execute("pragma user_version = 1")
        old.execute("insert into subject(id, name) values (1, 'Linear Algebra')")
        old.execute(
            "insert into material(id, subject_id, kind, path, title) values (1, 1, 'pdf', 'notes.pdf', 'Notes')"
        )
        old.execute(
            "insert into section(id, material_id, title, page_from, page_to, ord, source, summary, markup) "
            "values (7, 1, ?, 1, 1, 0, 'toc', ?, 'done')",
            (case["section"], case["first"]["summary"]),
        )
        old.execute(
            "insert into term(id, section_id, term, weight, source) values (8, 7, ?, ?, ?)",
            (term["term"], term["weight"], term["source"]),
        )
        old.execute(
            "insert into task(id, material_id, section_id, label, page, status, marked_by, done_at) "
            "values (9, 1, 7, ?, ?, ?, ?, ?)",
            (task["label"], task["page"], task["status"], task["marked_by"], task["done_at"]),
        )
        old.commit()
        expected = _legacy_rows(old)

    versions = []
    for _ in range(2):
        with closing(open_db(path)) as db:
            versions.append(db.execute("pragma user_version").fetchone()[0])
            assert _legacy_rows(db) == expected
            assert db.execute("pragma foreign_key_check").fetchall() == []

    assert versions == [len(MIGRATIONS)] * 2


def test_remarkup_fixture_has_two_valid_responses_and_a_manual_edit_conflict():
    cases = load_cases()
    scenario = cases["remarkup"]
    section = next(case for case in cases["textbook"]["sections"] if case["title"] == scenario["section"])
    first, second = [parse_markup_json(json.dumps(scenario[key])) for key in ("first", "second")]
    for result in (first, second):
        validate_markup(result, section["prerequisites"])

    edit = scenario["user_term"]
    assert first.summary != second.summary
    assert edit["original"] in first.terms and edit["original"] in second.terms
    assert scenario["obsolete_term"] in first.terms and scenario["obsolete_term"] not in second.terms
    expected_terms = scenario["expected"]["terms"]
    assert len(set(expected_terms)) == len(expected_terms)
    assert set(expected_terms) == (set(second.terms) - {edit["original"]}) | {edit["term"]}
    task = scenario["user_task"]
    assert any((item["label"], item["page"]) == (task["label"], task["page"]) for item in cases["worksheet"]["tasks"])


def test_v3_adds_section_kind_empty_for_existing_sections(tmp_path):
    path = tmp_path / "v2.db"
    with closing(open_db(path)) as db:
        db.execute("insert into subject(id, name) values (1, 'Crypto')")
        db.execute("insert into material(id, subject_id, kind, path, title) values (1, 1, 'pdf', 'a.pdf', 'A')")
        db.execute("insert into section(id, material_id, title, page_from, page_to, ord, source) "
                   "values (1, 1, 'Index', 9, 9, 0, 'toc')")
        db.commit()
        assert db.execute("select kind from section").fetchone()[0] is None
        for bad in ("appendix", ""):
            try:
                db.execute("update section set kind = ? where id = 1", (bad,))
            except sqlite3.IntegrityError:
                pass
            else:
                raise AssertionError(f"kind {bad!r} accepted")
