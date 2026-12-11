"""Functional expectations for ordinary library operations and recoverable storage failures."""
import io
import json
import shutil
import zipfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from fastapi.testclient import TestClient

from most.api.app import create_app
from most.library.bundle import export_library, import_library
from most.library.ingest import ingest_pdf, ingest_text, rechunk_material, refresh_library
from most.library.progress import record_page
from most.live.kind import classify
from most.live.trigger import Trigger
from most.runtime import Runtime
from most.screen.items import Box
from most.screen.ocr import Line, blocks
from tests.unit import pdf_factory
from tests.unit.test_api import upload
from tests.unit.test_bundle import Lib, marked_up


@pytest.fixture
def api(data_dir, monkeypatch):
    monkeypatch.setenv("MOST_PROFILE", "fake")
    with TestClient(create_app()) as client:
        yield client


def test_restart_after_an_interrupted_vector_write(data_dir, tmp_path, monkeypatch):
    monkeypatch.setenv("MOST_PROFILE", "fake")
    rt = Runtime.open()
    ingest_pdf(pdf_factory.with_toc(tmp_path / "before.pdf"), "Study", rt.db, rt.embedder, rt.index)
    save = rt.index.save

    def interrupt(name, array):
        if name == "chunk_ids":
            raise OSError("disk unavailable")
        save(name, array)

    with patch.object(rt.index, "save", side_effect=interrupt), pytest.raises(OSError, match="disk unavailable"):
        ingest_pdf(pdf_factory.with_headings(tmp_path / "after.pdf"), "Science", rt.db, rt.embedder, rt.index)
    rt.db.close()
    reopened = Runtime.open()
    try:
        assert "RSA" in reopened.snapshot.titles
    finally:
        reopened.db.close()


def test_recut_vectors_match_the_current_words(tmp_path):
    lib = Lib(tmp_path / "data")
    source = tmp_path / "Lecture.txt"
    source.write_text("apples pears peaches plums", encoding="utf-8")
    mid = ingest_text(source, "Study", lib.db, lib.emb, lib.idx)
    source.write_text("entropy thermal conduction equilibrium", encoding="utf-8")
    assert rechunk_material(lib.db, mid) == 1
    assert refresh_library(lib.db, lib.emb, lib.idx)
    text, = lib.one("select text from chunk")
    np.testing.assert_allclose(lib.idx.load("chunks")[0], lib.emb.embed_query(text))


def test_failed_replacement_preserves_the_local_markup(tmp_path):
    source, pdf = marked_up(tmp_path / "source")
    archive = export_library(source.db, source.root, tmp_path / "books.zip")
    dest = Lib(tmp_path / "destination")
    ingest_pdf(pdf, "Local", dest.db, dest.emb, dest.idx)
    with dest.db:
        dest.db.execute("update section set summary='Local draft' where title='RSA'")
    # Simulate the write to the destination disk failing after the archive has passed validation.
    with patch("most.library.bundle._append", side_effect=OSError("disk unavailable")):
        with pytest.raises(OSError, match="disk unavailable"):
            import_library(dest.db, dest.root, archive.path, dest.emb, dest.idx)
    dest.db.close()
    reopened = Lib(dest.root)
    assert reopened.one("select summary from section where title='RSA'") == ("Local draft",)


def test_failed_import_leaves_the_vectors_and_the_book_files_as_they_were(tmp_path):
    source, pdf = marked_up(tmp_path / "source")
    archive = export_library(source.db, source.root, tmp_path / "books.zip")
    dest = Lib(tmp_path / "destination")
    ingest_pdf(pdf, "Local", dest.db, dest.emb, dest.idx)
    before = {p.name: p.read_bytes() for p in dest.idx.dir.glob("*.npy")}
    books = sorted(p.name for p in (dest.root / "materials").glob("*")) if (dest.root / "materials").exists() else []
    with patch("most.library.bundle._append", side_effect=OSError("disk unavailable")):
        with pytest.raises(OSError, match="disk unavailable"):
            import_library(dest.db, dest.root, archive.path, dest.emb, dest.idx)
    assert {p.name: p.read_bytes() for p in dest.idx.dir.glob("*.npy")} == before
    assert sorted(p.name for p in (dest.root / "materials").glob("*")) == books


def test_api_exports_only_the_selected_material(api, tmp_path):
    selected = upload(api, pdf_factory.with_toc(tmp_path / "first.pdf"))["material_id"]
    upload(api, pdf_factory.with_headings(tmp_path / "second.pdf"))
    response = api.get("/api/library/export", params={"material": selected})
    response.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        materials = json.loads(archive.read("manifest.json"))["materials"]
    assert [m["id"] for m in materials] == [selected]


def test_metadata_only_bundle_keeps_existing_pdf_readable(tmp_path):
    source, pdf = marked_up(tmp_path / "source")
    dest = Lib(tmp_path / "destination")
    local = tmp_path / "local-copy.pdf"
    shutil.copyfile(pdf, local)
    ingest_pdf(local, "Study", dest.db, dest.emb, dest.idx)
    pdf.rename(tmp_path / "moved-source.pdf")
    archive = export_library(source.db, source.root, tmp_path / "metadata.zip")
    assert archive.missing_files
    import_library(dest.db, dest.root, archive.path, dest.emb, dest.idx)
    file_in_reader = Path(dest.one("select path from material")[0])
    assert file_in_reader.is_file()
    assert file_in_reader.read_bytes() == local.read_bytes()


def test_zero_weight_does_not_become_a_strong_term(api, tmp_path):
    upload(api, pdf_factory.with_toc(tmp_path / "crypto.pdf"))
    material = api.get("/api/library").json()["subjects"][0]["materials"][0]
    sid = next(s["id"] for s in material["sections"] if s["title"] == "RSA")
    terms = api.get(f"/api/sections/{sid}").json()["markup"]["terms"]
    term = next(t for t in terms if t["term"].lower() == "rsa")
    api.patch(f"/api/terms/{term['id']}", json={"term": "velocimetry", "weight": 0}).raise_for_status()
    hits = api.post("/api/probe", json={"text": "velocimetry"}).json()["decision"]["trace"]["term_hits"]
    assert all(h["weight"] == 0 for h in hits if h["section_id"] == sid)


@pytest.mark.parametrize("route", ["watch?v=", "shorts/"])
def test_switching_videos_starts_a_new_dwell_period(route):
    trigger = Trigger()
    for now, clip in [(0.0, "A"), (1.9, "B")]:
        trigger.screen(classify("chrome.exe", "Watch", f"https://www.youtube.com/{route}{clip}"), now)
    assert not trigger.due(2.01)
    assert trigger.due(3.91)


def test_time_in_another_book_is_excluded_from_the_previous_visit(tmp_path):
    lib = Lib(tmp_path / "library")
    a = ingest_pdf(pdf_factory.with_toc(tmp_path / "a.pdf"), "A", lib.db, lib.emb, lib.idx)
    b = ingest_pdf(pdf_factory.with_headings(tmp_path / "b.pdf"), "B", lib.db, lib.emb, lib.idx)
    for material, now in [(a, 1000), (b, 1010), (b, 1290), (a, 1300)]:
        record_page(lib.db, material, 1, now=now)
    seconds, = lib.one("select sum(ts_to - ts_from) from reading")
    assert seconds <= 300


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="#59: a source domain is mistaken for the address bar")
def test_source_link_in_caption_keeps_the_title_above_it():
    title = "Why ocean waves carry energy"
    lines = [Line(title, Box(80, 45, 490, 30)), Line("example.org", Box(80, 112, 165, 30)),
             Line("Five recipes for cold nights", Box(80, 570, 420, 30))]
    assert any(title in item.text_seen for item in blocks(lines, 1400, 900))


def test_a_bundle_cannot_point_the_reader_at_a_file_outside_the_library(tmp_path):
    # A metadata-only bundle carries the source machine's path. Even when a file sits at that path here, the
    # reader must not be pointed at it: a crafted bundle could name any file on the disk.
    source, pdf = marked_up(tmp_path / "source")
    hidden = tmp_path / "away.pdf"
    pdf.rename(hidden)
    archive = export_library(source.db, source.root, tmp_path / "metadata.zip")
    assert archive.missing_files
    hidden.rename(pdf)  # the path the bundle names exists on this machine now
    dest = Lib(tmp_path / "destination")
    import_library(dest.db, dest.root, archive.path, dest.emb, dest.idx)
    path = Path(dest.one("select path from material")[0])
    assert path != pdf and path.is_relative_to((dest.root / "materials").resolve())


def test_reading_time_goes_to_the_book_on_screen(tmp_path):
    lib = Lib(tmp_path / "library")
    a = ingest_pdf(pdf_factory.with_toc(tmp_path / "a.pdf"), "A", lib.db, lib.emb, lib.idx)
    b = ingest_pdf(pdf_factory.with_headings(tmp_path / "b.pdf"), "B", lib.db, lib.emb, lib.idx)
    for material, now in [(a, 1000), (b, 1010), (b, 1290), (a, 1300), (a, 1300 + 31 * 60)]:
        record_page(lib.db, material, 1, now=now)
    per_book = dict(lib.db.execute("select material_id, sum(ts_to - ts_from) from reading group by material_id"))
    assert per_book == {a: 10, b: 290}  # after a pause longer than a visit nothing is counted for the gap
