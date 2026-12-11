"""Vibe of a subject (owner, 2026-12-11): how it is studied, in the model's own words, and the vector of that
description. No axes and no list of subjects in code; closeness of subjects = vibe plus topic."""
import json
from contextlib import closing

import numpy as np
import pytest
from fastapi.testclient import TestClient

from most.library.bundle import export_library, import_library
from most.library.ingest import ingest_pdf, refresh_library
from most.library.markup import build_style_messages, describe_style
from most.library.vibe import embed_vibes, generate_vibe, set_vibe_text, style_context, subject_similarity
from tests.unit import pdf_factory
from tests.unit.test_bundle import Lib


class Writer:
    """A setup model that describes every subject by the words it was shown."""

    def __init__(self):
        self.calls = []

    def chat(self, role, messages, *, temperature):
        self.calls.append(messages)
        text = messages[-1]["content"]
        style = ("Proof-heavy reading and careful derivations." if "RSA" in text
                 else "Lab work with measurements and plots.")
        return json.dumps({"style": style})


@pytest.fixture
def lib(tmp_path):
    lib = Lib(tmp_path / "library")
    ingest_pdf(pdf_factory.with_toc(tmp_path / "crypto.pdf"), "Cryptography", lib.db, lib.emb, lib.idx)
    ingest_pdf(pdf_factory.with_headings(tmp_path / "physics.pdf"), "Physics", lib.db, lib.emb, lib.idx)
    return lib


def subject(lib, name):
    return lib.one("select id from subject where name = ?", name)[0]


def test_the_style_prompt_has_no_axes_and_asks_for_the_way_of_studying_not_the_topic():
    messages = build_style_messages("Topology", "Books: Munkres\nSections: Compactness; Connectedness")
    system = messages[0]["content"]
    assert "Do not name the subject" in system and "English" in system
    assert json.loads(messages[1]["content"].split("\n\nSource text:\n")[0])["subject"] == "Topology"


def test_describe_style_rejects_an_answer_without_a_description():
    class Empty:
        def chat(self, role, messages, *, temperature):
            return json.dumps({"style": "   "})
    with pytest.raises(ValueError):
        describe_style(Empty(), "Topology", "Sections: Compactness")


def test_the_model_sees_the_books_sections_and_summaries_of_the_subject(lib):
    with lib.db:
        lib.db.execute("update section set summary = 'Modular exponentiation with a public and a private key.', "
                       "markup = 'done' where title = 'RSA'")
    name, text = style_context(lib.db, subject(lib, "Cryptography"))
    assert name == "Cryptography" and "RSA" in text and "Modular exponentiation" in text


def test_the_model_writes_the_vibe_but_never_over_a_description_the_person_wrote(lib):
    sid = subject(lib, "Cryptography")
    writer = Writer()
    assert generate_vibe(lib.db, writer, sid) == "Proof-heavy reading and careful derivations."
    assert lib.one("select vibe_text, vibe_source from subject where id = ?", sid) == (
        "Proof-heavy reading and careful derivations.", "model")
    set_vibe_text(lib.db, sid, "Long proofs, slow and quiet.")
    assert generate_vibe(lib.db, writer, sid) is None                      # the person's text stays
    assert lib.one("select vibe_text, vibe_source from subject where id = ?", sid) == ("Long proofs, slow and quiet.", "user")
    assert generate_vibe(lib.db, writer, sid, force=True)                   # asked for explicitly: the model writes again
    set_vibe_text(lib.db, sid, "")                                          # cleared: the model may write it next time
    assert lib.one("select vibe_text, vibe_source from subject where id = ?", sid) == ("", "")


def test_a_vibe_vector_follows_its_description(lib):
    sid = subject(lib, "Cryptography")
    set_vibe_text(lib.db, sid, "Long proofs, slow and quiet.")
    embed_vibes(lib.db, lib.emb, lib.idx)
    first = lib.idx.load("vibes")[0].copy()
    np.testing.assert_allclose(first, lib.emb.embed_queries(["Long proofs, slow and quiet."])[0], atol=1e-6)
    set_vibe_text(lib.db, sid, "Coding exercises against a test suite.")
    embed_vibes(lib.db, lib.emb, lib.idx)
    assert not np.allclose(lib.idx.load("vibes")[0], first)
    set_vibe_text(lib.db, sid, "")
    embed_vibes(lib.db, lib.emb, lib.idx)
    assert len(lib.idx.load("vibe_ids")) == 0


def test_closeness_is_symmetric_and_mixes_vibe_and_topic_by_the_configured_weight(lib):
    crypto, physics = subject(lib, "Cryptography"), subject(lib, "Physics")
    set_vibe_text(lib.db, crypto, "Long proofs, slow and quiet.")
    set_vibe_text(lib.db, physics, "Lab work with measurements and plots.")
    assert refresh_library(lib.db, lib.emb, lib.idx)
    table = subject_similarity(lib.db, lib.idx, vibe_weight=0.25)
    assert [s["name"] for s in table["subjects"]] == ["Cryptography", "Physics"]
    vibe, topic, both = (np.asarray(table[k], dtype=float) for k in ("vibe", "topic", "combined"))
    for m in (vibe, topic, both):
        np.testing.assert_allclose(m, m.T, atol=1e-6)
        np.testing.assert_allclose(np.diag(m), 1.0, atol=1e-5)
    np.testing.assert_allclose(both, 0.25 * vibe + 0.75 * topic, atol=1e-6)


def test_without_a_vibe_closeness_is_the_topic_alone(lib):
    assert refresh_library(lib.db, lib.emb, lib.idx)
    table = subject_similarity(lib.db, lib.idx, vibe_weight=0.5)
    assert table["vibe"][0][1] is None
    assert table["combined"][0][1] == pytest.approx(table["topic"][0][1])


def test_the_vibe_travels_with_the_library_and_gets_its_vector_on_the_other_machine(lib, tmp_path):
    set_vibe_text(lib.db, subject(lib, "Cryptography"), "Long proofs, slow and quiet.")
    archive = export_library(lib.db, lib.root, tmp_path / "books.zip")
    dest = Lib(tmp_path / "destination")
    import_library(dest.db, dest.root, archive.path, dest.emb, dest.idx)
    assert dest.one("select vibe_text, vibe_source from subject where name = 'Cryptography'") == (
        "Long proofs, slow and quiet.", "user")
    assert len(dest.idx.load("vibe_ids")) == 1


def test_api_edits_the_vibe_with_its_vector_at_once_and_serves_the_closeness_table(data_dir, tmp_path, monkeypatch):
    from most.api.app import create_app
    from tests.unit.test_api import upload
    monkeypatch.setenv("MOST_PROFILE", "fake")
    app = create_app(setup=Writer())
    with closing(app.state.rt.db), TestClient(app) as client:
        upload(client, pdf_factory.with_toc(tmp_path / "crypto.pdf"), subject="Cryptography")
        upload(client, pdf_factory.with_headings(tmp_path / "physics.pdf"), subject="Physics")
        sid = next(s["id"] for s in client.get("/api/library").json()["subjects"] if s["name"] == "Cryptography")
        edited = client.patch(f"/api/subjects/{sid}/markup", json={"vibe_text": "Long proofs, slow and quiet."}).json()
        assert (edited["vibe_text"], edited["vibe_source"]) == ("Long proofs, slow and quiet.", "user")
        assert sid in app.state.rt.index.load("vibe_ids").tolist()        # the vector is there at once
        table = client.get("/api/subjects/similarity").json()
        assert len(table["subjects"]) == 2 and table["vibe_weight"] == 0.5
        described = client.post(f"/api/subjects/{sid}/vibe").json()         # asked for: the model writes again
        assert (described["vibe_text"], described["vibe_source"]) == ("Proof-heavy reading and careful derivations.", "model")


# ---------- the vibe's own model (owner, 2026-12-11: gpt-oss-20b low writes it better than the 27B) ----------

class Roles(Writer):
    """A setup client that remembers which role was asked and says which roles its server has loaded."""

    def __init__(self, loaded=("vibe", "setup")):
        super().__init__()
        self.roles, self.loaded = [], set(loaded)

    def chat(self, role, messages, *, temperature):
        self.roles.append(role)
        return super().chat(role, messages, temperature=temperature)

    def serves(self, role):
        return role in self.loaded


def test_the_vibe_is_written_by_its_own_role_when_the_profile_has_one(lib):
    from most.library.vibe import vibe_role
    assert vibe_role({"setup": object(), "vibe": object()}) == "vibe"
    assert vibe_role({"setup": object()}) == "setup"              # no vibe role: the markup model writes it
    client = Roles()
    generate_vibe(lib.db, client, subject(lib, "Cryptography"), role="vibe")
    assert set(client.roles) == {"vibe"}


def test_cli_vibe_describes_every_subject_and_refuses_a_server_with_another_model(data_dir, tmp_path, monkeypatch, capsys):
    import most.__main__ as cli
    from most.__main__ import main
    monkeypatch.setenv("MOST_PROFILE", "fake")
    assert main(["ingest", str(pdf_factory.with_toc(tmp_path / "crypto.pdf")), "--subject", "Cryptography"]) == 0
    assert main(["ingest", str(pdf_factory.with_headings(tmp_path / "physics.pdf")), "--subject", "Physics"]) == 0
    monkeypatch.setattr(cli, "_vibe_client", lambda profile: Roles(loaded=()))
    capsys.readouterr()
    assert main(["vibe"]) == 3                                     # the 27B is loaded, not the vibe's model
    assert "not loaded" in capsys.readouterr().err
    monkeypatch.setattr(cli, "_vibe_client", lambda profile: Roles())
    assert main(["vibe"]) == 0
    out = capsys.readouterr().out
    assert "Cryptography: described" in out and "Physics: described" in out
    from most.store.db import open_db
    db = open_db()
    assert {r[0] for r in db.execute("select vibe_source from subject")} == {"model"}
