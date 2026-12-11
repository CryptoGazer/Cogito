"""A4: the person's context comes from the database — where they read now, what they read lately,
which tasks are open — not only from the "I'm here" marks (TASKS item 6)."""
import pytest
from fastapi.testclient import TestClient

from most.library.ingest import ingest_pdf
from most.library.progress import RECENT_DAYS, progress_state, record_page
from most.models.fake import FakeEmbedder
from most.store.db import open_db
from most.store.index import VectorIndex
from tests.unit import pdf_factory as pf

DAY = 86400.0
NOW = 1_800_000_000.0


@pytest.fixture
def lib(tmp_path):
    db = open_db(tmp_path / "most.db")
    emb = FakeEmbedder()
    mid = ingest_pdf(pf.with_toc(tmp_path / "a.pdf"), "Crypto", db, emb, VectorIndex(tmp_path, emb.model_id))
    ids = {t: i for i, t in db.execute("select id, title from section")}
    return db, mid, ids  # Intro p. 1-2, RSA p. 3-5, Diffie-Hellman p. 6-7


def test_a_page_is_placed_in_the_last_section_that_starts_on_or_before_it(lib):
    db, mid, ids = lib
    assert record_page(db, mid, 4, now=NOW) == ids["RSA"]
    assert tuple(db.execute("select last_page, last_section_id, updated_at from progress where material_id = ?",
                            (mid,)).fetchone()) == (4, ids["RSA"], NOW)
    assert record_page(db, mid, 6, now=NOW + 60) == ids["Diffie-Hellman"]
    assert db.execute("select count(*) from progress").fetchone()[0] == 1


def test_reading_in_one_section_is_one_visit_and_a_new_section_or_a_pause_starts_another(lib):
    db, mid, ids = lib
    record_page(db, mid, 3, now=NOW)
    record_page(db, mid, 4, now=NOW + 120)
    record_page(db, mid, 6, now=NOW + 240)          # another section
    record_page(db, mid, 7, now=NOW + 3600)         # same section after a long pause
    rows = db.execute("select section_id, page, ts_from, ts_to from reading order by id").fetchall()
    # RSA stays on screen until the switch: its visit ends at NOW + 240 (docs/bugs.md #54), not at its last event
    assert [tuple(r) for r in rows] == [(ids["RSA"], 4, NOW, NOW + 240),
                                        (ids["Diffie-Hellman"], 6, NOW + 240, NOW + 240),
                                        (ids["Diffie-Hellman"], 7, NOW + 3600, NOW + 3600)]


def test_record_page_rejects_an_unknown_material(lib):
    db, _, _ = lib
    with pytest.raises(LookupError):
        record_page(db, 999, 1, now=NOW)


def test_record_page_refuses_a_page_past_the_end_and_records_nothing(lib):
    db, mid, _ = lib
    with pytest.raises(ValueError, match="past the last page"):
        record_page(db, mid, 900, now=NOW)
    assert db.execute("select count(*) from reading").fetchone()[0] == 0
    assert db.execute("select count(*) from progress").fetchone()[0] == 0


def test_state_has_current_section_open_tasks_and_recent_reading(lib):
    db, mid, ids = lib
    record_page(db, mid, 1, now=NOW - 3 * DAY)                     # Intro, three days ago
    record_page(db, mid, 4, now=NOW - 60)                          # RSA, a minute ago: current
    db.execute("insert into task(material_id, section_id, label, page, status) values (?, ?, 'Problem 1', 6, 'todo')",
               (mid, ids["Diffie-Hellman"]))
    db.execute("insert into task(material_id, section_id, label, page, status) values (?, ?, 'Problem 2', 1, 'done')",
               (mid, ids["Intro"]))
    db.commit()
    s = progress_state(db, frozenset({7}), now=NOW)
    assert s.current == ids["RSA"]
    assert s.picked == frozenset({7})
    assert s.todo_task_sections == frozenset({ids["Diffie-Hellman"]})
    assert s.recent == frozenset({ids["Intro"]})                   # current is not also "recent"


def test_old_reading_is_neither_current_nor_recent(lib):
    db, mid, ids = lib
    record_page(db, mid, 4, now=NOW - (RECENT_DAYS + 1) * DAY)
    s = progress_state(db, frozenset(), now=NOW)
    assert s.current is None and s.recent == frozenset()


def test_empty_database_gives_the_picked_only_state(lib):
    db, _, _ = lib
    s = progress_state(db, frozenset({1}), now=NOW)
    assert (s.current, s.picked, s.todo_task_sections, s.recent) == (None, frozenset({1}), frozenset(), frozenset())


def test_runtime_state_comes_from_the_database(data_dir, tmp_path, monkeypatch):
    from most.runtime import Runtime
    monkeypatch.setenv("MOST_PROFILE", "fake")
    rt = Runtime.open()
    mid = ingest_pdf(pf.with_toc(tmp_path / "a.pdf"), "Crypto", rt.db, rt.embedder, rt.index)
    rsa = rt.db.execute("select id from section where title = 'RSA'").fetchone()[0]
    record_page(rt.db, mid, 4)
    rt.set_picked(frozenset({rsa}))
    s = rt.state()
    assert s.current == rsa and s.picked == frozenset({rsa})
    rt.db.close()


def test_reader_reports_pages_and_the_hub_sees_the_state(data_dir, tmp_path, monkeypatch):
    from contextlib import closing

    from most.api.app import create_app
    from tests.unit.test_api import upload
    monkeypatch.setenv("MOST_PROFILE", "fake")
    app = create_app()
    with closing(app.state.rt.db), TestClient(app) as client:
        mid = upload(client, pf.with_toc(tmp_path / "a.pdf"))["material_id"]
        r = client.put("/api/reading", json={"material_id": mid, "page": 4})
        rsa = r.json()["section_id"]
        assert r.status_code == 200 and rsa is not None
        state = client.get("/api/state").json()
        assert state["current"] == rsa and state["recent"] == [] and state["todo_task_sections"] == []
        assert client.put("/api/reading", json={"material_id": 999, "page": 1}).status_code == 404
        assert client.put("/api/reading", json={"material_id": mid, "page": 0}).status_code == 422
        # past the last page of the PDF (docs/bugs.md #55): refused, nothing recorded; the last page itself is fine
        assert client.put("/api/reading", json={"material_id": mid, "page": 900}).status_code == 422
        assert client.put("/api/reading", json={"material_id": mid, "page": 7}).status_code == 200
