"""#72: an overview section (a chapter introduction, an outline, an agenda, learning goals) took posts meant for the
chapter that explains them (FinalSkript «0 Übersicht»: 7 of 89 English titles, on Qwen embeddings). The markup model
says which sections are overviews - no list of titles, any language. An overview stays in search but is never a
hook's target, unless the person says it is content (the hub's content/service switch)."""
import json

import pytest

from most.config import EngineParams
from most.engine.pipeline import Engine
from most.engine.progress import ProgressState
from most.engine.recommend.base import ThresholdRecommender
from most.engine.snapshot import load_snapshot
from most.engine.types import Post
from most.library import markup as mk
from most.library.bundle import export_library, import_library
from most.library.ingest import ingest_pdf
from most.library.markup_store import clear_section, save_section
from most.library.search import search_chunks
from tests.unit import pdf_factory as pf
from tests.unit.test_bundle import Lib

ANSWER = {"summary": "s.", "terms": ["a1", "b2", "c3", "d4", "e5"], "topics": [], "skills": [], "prereq_titles": []}
CHAPTERS = (("Intro", 2), ("RSA", 2), ("Diffie-Hellman", 2))
POST = "Intro. Public key cryptography uses a pair of keys. The modulus is the product of two primes."


def test_the_prompt_asks_for_it_and_the_version_moves():
    assert "overview" in mk._SECTION_PROMPT and mk.PROMPT_VERSION == 4


@pytest.mark.parametrize("value, overview", [(True, True), (False, False), ("true", True), ("false", False), (None, False)])
def test_the_answer_says_whether_the_section_is_an_overview(value, overview):
    answer = dict(ANSWER) if value is None else {**ANSWER, "overview": value}
    assert mk.parse_markup_json(json.dumps(answer)).overview is overview  # missing: not an overview


def library(tmp_path):
    lib = Lib(tmp_path / "lib")
    ingest_pdf(pf.with_toc(tmp_path / "c.pdf", chapters=CHAPTERS), "Crypto", lib.db, lib.emb, lib.idx)
    return lib


def top(lib):
    snap = load_snapshot(lib.db, lib.idx)
    d = Engine(snap, lib.emb, ThresholdRecommender(), EngineParams()).evaluate(Post(POST), ProgressState())
    return [t.title for t in d.trace.top], snap


def mark(lib, title, markup):
    with lib.db:
        save_section(lib.db, lib.sid(title), markup, "test-model")


def test_an_overview_is_searched_but_never_hooked_and_content_brings_it_back(tmp_path):
    lib = library(tmp_path)
    assert top(lib)[0][0] == "Intro"
    mark(lib, "Intro", mk.parse_markup_json(json.dumps({**ANSWER, "overview": True})))
    assert lib.one("select overview from section where title = 'Intro'") == (1,)
    titles, snap = top(lib)
    assert "Intro" not in titles
    found = {snap.titles[snap.chunk_section_idx[h.index]] for h in search_chunks(POST, snap, lib.emb, k=10)}
    assert "Intro" in found                                    # the reader and the search still find it
    lib.db.execute("update section set kind = 'content' where title = 'Intro'")  # the person: it is content
    lib.db.commit()
    assert top(lib)[0][0] == "Intro"


def test_a_new_markup_or_a_cleared_one_takes_the_mark_away(tmp_path):
    lib = library(tmp_path)
    mark(lib, "Intro", mk.parse_markup_json(json.dumps({**ANSWER, "overview": True})))
    mark(lib, "Intro", mk.parse_markup_json(json.dumps({**ANSWER, "overview": False})))
    assert lib.one("select overview from section where title = 'Intro'") == (0,)
    mark(lib, "Intro", mk.parse_markup_json(json.dumps({**ANSWER, "overview": True})))
    with lib.db:
        clear_section(lib.db, lib.sid("Intro"))
    assert lib.one("select overview from section where title = 'Intro'") == (0,)


def test_the_mark_travels_in_a_bundle(tmp_path):
    big = library(tmp_path)
    mark(big, "Intro", mk.parse_markup_json(json.dumps({**ANSWER, "overview": True})))
    out = tmp_path / "b.zip"
    export_library(big.db, big.root, out)
    mac = Lib(tmp_path / "mac")
    import_library(mac.db, mac.root, out, mac.emb, mac.idx)
    assert mac.one("select overview from section where title = 'Intro'") == (1,)
    assert "Intro" not in top(mac)[0]


def test_the_library_list_shows_it(tmp_path, monkeypatch, data_dir):
    from fastapi.testclient import TestClient
    from most.api.app import create_app
    from tests.unit.test_api import upload
    monkeypatch.setenv("MOST_PROFILE", "fake")
    with TestClient(create_app()) as client:
        upload(client, pf.with_toc(tmp_path / "c.pdf", chapters=CHAPTERS))
        sections = client.get("/api/library").json()["subjects"][0]["materials"][0]["sections"]
        assert all(s["overview"] is False for s in sections)


def test_a_long_chapter_is_never_an_overview_whatever_the_model_says(tmp_path):
    # the 27B once called «6.3 Processes and Concurrency» (5 576 words) an overview; overviews here had 23-974 words
    lib = library(tmp_path)
    words = sum(len(t.split()) for (t,) in lib.db.execute(
        "select text from chunk where section_id = ?", (lib.sid("RSA"),)))
    said = mk.parse_markup_json(json.dumps({**ANSWER, "overview": True}))
    with lib.db:
        save_section(lib.db, lib.sid("RSA"), said, "m", overview_max_words=words - 1)
    assert lib.one("select overview from section where title = 'RSA'") == (0,)
    with lib.db:
        save_section(lib.db, lib.sid("RSA"), said, "m", overview_max_words=words)
    assert lib.one("select overview from section where title = 'RSA'") == (1,)
    with lib.db:
        save_section(lib.db, lib.sid("RSA"), said, "m", overview_max_words=0)  # 0: the mark is off
    assert lib.one("select overview from section where title = 'RSA'") == (0,)


@pytest.mark.parametrize("value", ["-1", "1.5", "true"])
def test_the_guard_is_a_whole_number(tmp_path, value):
    from most.config import ConfigError, load_config
    path = tmp_path / "c.toml"
    path.write_text(f"[library]\noverview_max_words = {value}\n[profiles.p]\nbase_url = 'fake://'\napi_key = 'x'\n"
                    "[profiles.p.roles.embed]\nmodel = 'fake'\n")
    with pytest.raises(ConfigError, match="overview_max_words"):
        load_config(path, profile="p")


def test_the_shipped_guard():
    from most.config import load_config
    assert load_config(profile="fake").library.overview_max_words == 1000
