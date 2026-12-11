import numpy as np
import pytest

from most.library.ingest import IngestError, ingest_pdf
from most.library.pdf import NO_TEXT_LAYER
from most.models.client import ModelError
from most.models.fake import FakeEmbedder
from most.store.db import open_db
from most.store.index import VectorIndex
from tests.unit import pdf_factory as pf


@pytest.fixture
def env(tmp_path):
    db = open_db(tmp_path / "most.db")
    emb = FakeEmbedder()
    return db, emb, VectorIndex(tmp_path, emb.model_id), tmp_path


def count(db, table):
    return db.execute(f"select count(*) from {table}").fetchone()[0]


def test_pdf_reaches_ready_with_sections_chunks_and_index(env):
    db, emb, idx, tmp = env
    mid = ingest_pdf(pf.with_toc(tmp / "a.pdf"), "Crypto", db, emb, idx)
    assert db.execute("select status from material where id=?", (mid,)).fetchone()[0] == "ready"
    assert count(db, "section") == 3
    n_chunks = count(db, "chunk")
    assert n_chunks >= 3
    assert idx.load("chunks").shape == (n_chunks, FakeEmbedder.dim)
    assert sorted(idx.load("chunk_ids").tolist()) == [r[0] for r in db.execute("select id from chunk order by id")]
    assert idx.load("sections").shape[0] == 3
    assert idx.load("bg_mu").shape == (3,) and idx.load("bg_sigma").shape == (3,)


def test_title_terms_are_stored_with_weights(env):
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_toc(tmp / "a.pdf"), "Crypto", db, emb, idx)
    rows = db.execute("select term, weight from term where source='title'").fetchall()
    terms = {r[0] for r in rows}
    assert {"rsa", "diffie-hellman"} <= terms
    assert all(0.0 <= r[1] <= 1.0 for r in rows)


def test_same_file_twice_makes_no_duplicates(env):
    db, emb, idx, tmp = env
    p = pf.with_toc(tmp / "a.pdf")
    a = ingest_pdf(p, "Crypto", db, emb, idx)
    b = ingest_pdf(p, "Crypto", db, emb, idx)
    assert a == b and count(db, "material") == 1 and count(db, "section") == 3


def test_failure_during_embedding_resumes_without_rechunking(env):
    db, _, idx, tmp = env

    class Broken(FakeEmbedder):
        def embed_docs(self, texts, titles, subjects=None, materials=None):
            raise ModelError("embed: timeout")

    p = pf.with_toc(tmp / "a.pdf")
    with pytest.raises(ModelError):
        ingest_pdf(p, "Crypto", db, Broken(), idx)
    assert db.execute("select status from material").fetchone()[0] == "chunked"
    chunks_before = count(db, "chunk")
    ingest_pdf(p, "Crypto", db, FakeEmbedder(), idx)
    assert db.execute("select status from material").fetchone()[0] == "ready"
    assert count(db, "chunk") == chunks_before


def test_image_only_pdf_is_rejected_and_not_stored(env):
    db, emb, idx, tmp = env
    with pytest.raises(IngestError, match="OCRmyPDF"):
        ingest_pdf(pf.images_only(tmp / "f.pdf"), "Crypto", db, emb, idx)
    assert count(db, "material") == 0
    assert NO_TEXT_LAYER.startswith("This PDF")


def test_new_embedding_model_reindexes_everything(env):
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_toc(tmp / "a.pdf"), "Crypto", db, emb, idx)
    other = FakeEmbedder("fake-embed-other")
    idx2 = VectorIndex(tmp, other.model_id)
    ingest_pdf(pf.with_headings(tmp / "b.pdf"), "Signals", db, other, idx2)
    assert idx2.load("chunks").shape[0] == count(db, "chunk")  # both materials, new model
    assert idx2.load("sections").shape[0] == count(db, "section")


def test_two_materials_share_one_library_index(env):
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_toc(tmp / "a.pdf"), "Crypto", db, emb, idx)
    ingest_pdf(pf.with_headings(tmp / "b.pdf"), "Signals", db, emb, idx)
    assert count(db, "subject") == 2
    assert idx.load("sections").shape[0] == 6
    assert np.allclose(np.linalg.norm(idx.load("sections"), axis=1), 1.0, atol=1e-5)


def test_progress_callback_reports_steps(env):
    db, emb, idx, tmp = env
    steps = []
    ingest_pdf(pf.with_toc(tmp / "a.pdf"), "Crypto", db, emb, idx, on_progress=lambda s, d, t: steps.append(s))
    assert [s for i, s in enumerate(steps) if s not in steps[:i]] == ["structure", "chunk", "terms", "embed", "library", "ready"]


def test_rebuild_after_deleting_every_material_does_not_crash(env):
    from most.library.ingest import rebuild_library
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_toc(tmp / "a.pdf"), "Crypto", db, emb, idx)
    db.execute("delete from material")
    db.commit()
    rebuild_library(db, emb, idx, lambda *a: None)
    assert idx.load("sections").shape[0] == 0 and idx.load("chunks").shape[0] == 0


# ---------- markup summaries become section vectors (M3, workplan L6) ----------

def mark_done(db, title, summary):
    sid = db.execute("select id from section where title = ?", (title,)).fetchone()[0]
    db.execute("update section set summary = ?, markup = 'done' where id = ?", (summary, sid))
    db.commit()
    return sid


def section_row(idx, sid):
    return idx.load("sections")[list(idx.load("section_ids")).index(sid)]


def test_marked_up_section_uses_its_summary_vector_and_others_keep_chunk_mean(env):
    from most.library.ingest import embed_summaries, rebuild_library
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_toc(tmp / "a.pdf"), "Crypto", db, emb, idx)
    before = idx.load("sections").copy()
    rsa = mark_done(db, "RSA", "RSA encrypts with a public key; security rests on factoring the modulus.")
    embed_summaries(db, emb, idx, lambda *a: None)
    rebuild_library(db, emb, idx, lambda *a: None)
    expected = emb.embed_docs(["RSA encrypts with a public key; security rests on factoring the modulus."],
                              ["RSA"], subjects=["Crypto"], materials=["a"])[0]
    assert np.allclose(section_row(idx, rsa), expected, atol=1e-6)
    others = [i for i, s in enumerate(idx.load("section_ids")) if s != rsa]
    assert np.allclose(idx.load("sections")[others], before[others], atol=1e-6)


def test_summaries_change_only_the_graph_not_chunks_or_background(env):
    from most.library.ingest import embed_summaries, rebuild_library
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_toc(tmp / "a.pdf"), "Crypto", db, emb, idx)
    chunks, mu, sigma = idx.load("chunks").copy(), idx.load("bg_mu").copy(), idx.load("bg_sigma").copy()
    mark_done(db, "RSA", "Public-key encryption and digital signatures.")
    embed_summaries(db, emb, idx, lambda *a: None)
    rebuild_library(db, emb, idx, lambda *a: None)
    assert np.array_equal(idx.load("chunks"), chunks)
    assert np.array_equal(idx.load("bg_mu"), mu) and np.array_equal(idx.load("bg_sigma"), sigma)


def test_summary_is_embedded_once_and_again_only_when_its_text_changes(env):
    from most.library.ingest import embed_summaries
    db, _, _, tmp = env
    calls = []

    class Counting(FakeEmbedder):
        def embed_docs(self, texts, titles, subjects=None, materials=None):
            calls.append(list(texts))
            return super().embed_docs(texts, titles, subjects, materials)

    emb = Counting()
    idx = VectorIndex(tmp, emb.model_id)
    ingest_pdf(pf.with_toc(tmp / "a.pdf"), "Crypto", db, emb, idx)
    rsa = mark_done(db, "RSA", "first summary")
    calls.clear()
    embed_summaries(db, emb, idx, lambda *a: None)
    embed_summaries(db, emb, idx, lambda *a: None)
    assert calls == [["first summary"]]
    mark_done(db, "RSA", "edited summary")
    embed_summaries(db, emb, idx, lambda *a: None)
    assert calls[-1] == ["edited summary"]
    assert list(idx.load("summary_ids")) == [rsa]


def test_sections_not_done_or_deleted_lose_their_summary_vectors(env):
    from most.library.ingest import embed_summaries, rebuild_library
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_toc(tmp / "a.pdf"), "Crypto", db, emb, idx)
    before = idx.load("sections").copy()
    rsa = mark_done(db, "RSA", "a summary")
    embed_summaries(db, emb, idx, lambda *a: None)
    db.execute("update section set markup = 'error' where id = ?", (rsa,))
    db.commit()
    rebuild_library(db, emb, idx, lambda *a: None)  # stale vector is ignored even before re-embedding
    assert np.allclose(idx.load("sections"), before, atol=1e-6)
    embed_summaries(db, emb, idx, lambda *a: None)
    assert len(idx.load("summary_ids")) == 0


def test_new_embedding_model_reembeds_summaries_during_ingest(env):
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_toc(tmp / "a.pdf"), "Crypto", db, emb, idx)
    rsa = mark_done(db, "RSA", "a summary about RSA")
    other = FakeEmbedder("fake-embed-other")
    idx2 = VectorIndex(tmp, other.model_id)
    ingest_pdf(pf.with_headings(tmp / "b.pdf"), "Signals", db, other, idx2)
    assert list(idx2.load("summary_ids")) == [rsa]


# ---------- refresh after markup: the stitch point for the markup queue ----------

def test_refresh_library_applies_new_summaries(env):
    from most.library.ingest import refresh_library
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_toc(tmp / "a.pdf"), "Crypto", db, emb, idx)
    rsa = mark_done(db, "RSA", "RSA and the factoring problem.")
    assert refresh_library(db, emb, idx) is True
    expected = emb.embed_docs(["RSA and the factoring problem."], ["RSA"])[0]
    assert np.allclose(section_row(idx, rsa), expected, atol=1e-6)


def test_refresh_library_with_embed_server_down_keeps_library_and_catches_up_later(env):
    from most.library.ingest import refresh_library
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_toc(tmp / "a.pdf"), "Crypto", db, emb, idx)
    before = {name: idx.load(name).copy() for name in ("sections", "chunks", "bg_mu", "bg_sigma")}
    edges = db.execute("select a, b, kind, weight from edge_sim order by a, b, kind").fetchall()
    rsa = mark_done(db, "RSA", "RSA and the factoring problem.")

    class Down(FakeEmbedder):
        def embed_docs(self, *a, **kw):
            raise ModelError("embed: cannot reach http://127.0.0.1:13307/v1")

    assert refresh_library(db, Down(), idx) is False
    assert all(np.array_equal(idx.load(name), arr) for name, arr in before.items())
    assert db.execute("select a, b, kind, weight from edge_sim order by a, b, kind").fetchall() == edges
    assert refresh_library(db, emb, idx) is True
    assert not np.allclose(section_row(idx, rsa), before["sections"][list(idx.load("section_ids")).index(rsa)])


def test_refresh_library_keeps_markup_edges_and_model_terms(env):
    from most.library.ingest import refresh_library
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_toc(tmp / "a.pdf"), "Crypto", db, emb, idx)
    ids = dict(db.execute("select title, id from section"))
    db.execute("insert into edge_sim(a, b, kind, weight) values (?, ?, 'prereq', 1.0)", (ids["RSA"], ids["Intro"]))
    db.execute("insert into term(section_id, term, weight, source) values (?, 'modular exponentiation', 1.0, 'model')",
               (ids["RSA"],))
    db.execute("insert into term(section_id, term, weight, source) values (?, 'my rsa note', 2.0, 'user')", (ids["RSA"],))
    db.commit()
    mark_done(db, "RSA", "RSA summary")
    assert refresh_library(db, emb, idx) is True
    assert db.execute("select count(*) from edge_sim where kind = 'prereq'").fetchone()[0] == 1
    sources = {r[0] for r in db.execute("select source from term where section_id = ?", (ids["RSA"],))}
    assert {"model", "user", "title"} <= sources


# ---------- service sections (Index, Contents, Chapter Review, ...) ----------

SERVICE_BOOK = (("Contents", 1), ("RSA", 2), ("Chapter Review", 1), ("Diffie-Hellman", 2), ("Index", 1))


def chunks_of(db, title):
    return db.execute("select count(*) from chunk c join section s on s.id = c.section_id where s.title = ?",
                      (title,)).fetchone()[0]


def test_service_sections_stay_in_the_structure_without_chunks_terms_or_edges(env):
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_toc(tmp / "a.pdf", chapters=SERVICE_BOOK), "Crypto", db, emb, idx)
    titles = [r[0] for r in db.execute("select title from section order by ord")]
    assert titles == [t for t, _ in SERVICE_BOOK]  # the reader still shows them
    for service in ("Contents", "Chapter Review", "Index"):
        assert chunks_of(db, service) == 0
    assert chunks_of(db, "RSA") > 0 and chunks_of(db, "Diffie-Hellman") > 0
    terms = {r[0] for r in db.execute("select term from term")}
    assert not {"index", "contents", "chapter review", "review"} & terms
    service_ids = {r[0] for r in db.execute("select id from section where title in ('Contents', 'Chapter Review', 'Index')")}
    assert not db.execute("select count(*) from edge_sim where a in ({0}) or b in ({0})".format(
        ",".join(map(str, service_ids)))).fetchone()[0]


def test_search_never_returns_service_sections(env):
    from most.engine.snapshot import load_snapshot
    from most.library.search import search_chunks
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_toc(tmp / "a.pdf", chapters=SERVICE_BOOK), "Crypto", db, emb, idx)
    snap = load_snapshot(db, idx)
    hits = search_chunks("Index Chapter Review Contents public key", snap, emb, k=10)
    assert hits and all(snap.titles[snap.chunk_section_idx[h.index]] in ("RSA", "Diffie-Hellman") for h in hits)


def test_existing_library_loses_service_chunks_on_rebuild(env, monkeypatch):
    import most.library.ingest as ingest_mod
    from most.library.ingest import embed_missing, rebuild_library
    db, emb, idx, tmp = env
    monkeypatch.setattr(ingest_mod, "is_service_title", lambda title: False)  # a library from before the rule
    ingest_pdf(pf.with_toc(tmp / "a.pdf", chapters=SERVICE_BOOK), "Crypto", db, emb, idx)
    assert chunks_of(db, "Index") > 0
    monkeypatch.undo()
    embed_missing(db, emb, idx, lambda *a: None)
    rebuild_library(db, emb, idx, lambda *a: None)
    assert chunks_of(db, "Index") == 0 and chunks_of(db, "Chapter Review") == 0
    assert idx.load("chunks").shape[0] == count(db, "chunk") == len(idx.load("chunk_ids"))


# ---------- user edits of title terms survive rebuilds (V2 term.origin, protocol R3b) ----------

def test_title_terms_carry_their_origin(env):
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_toc(tmp / "a.pdf"), "Crypto", db, emb, idx)
    rows = db.execute("select term, origin from term where source = 'title'").fetchall()
    assert rows and all(origin == term for term, origin in rows)


def test_user_edit_of_a_title_term_is_not_reinserted_by_rebuild(env):
    from most.library.ingest import rebuild_library
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_toc(tmp / "a.pdf"), "Crypto", db, emb, idx)
    rsa = db.execute("select id from section where title = 'RSA'").fetchone()[0]
    term_id = db.execute("select id from term where section_id = ? and term = 'rsa'", (rsa,)).fetchone()[0]
    # exactly what PATCH /api/terms/{id} does
    db.execute("update term set origin = coalesce(origin, lower(term)), term = 'RSA cryptosystem', weight = 2.5, "
               "source = 'user' where id = ?", (term_id,))
    db.commit()
    rebuild_library(db, emb, idx, lambda *a: None)
    rows = db.execute("select term, weight, source, origin from term where section_id = ?", (rsa,)).fetchall()
    assert ("RSA cryptosystem", 2.5, "user", "rsa") in [tuple(r) for r in rows]
    assert not [r for r in rows if r["source"] == "title" and "rsa" in (r["term"], r["origin"])]


# ---------- the user overrides the service rule: section.kind (V3, protocol A2) ----------

def sid_of(db, title):
    return db.execute("select id from section where title = ?", (title,)).fetchone()[0]


def index_matches_db(db, idx):
    have = set(idx.load("chunk_ids").tolist())
    return have == {r[0] for r in db.execute("select id from chunk")} and idx.load("chunks").shape[0] == len(have)


def test_new_sections_have_no_kind_and_the_title_rule_decides(env):
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_toc(tmp / "a.pdf", chapters=SERVICE_BOOK), "Crypto", db, emb, idx)
    assert {r[0] for r in db.execute("select kind from section")} == {None}


def test_user_marks_a_content_section_as_service(env):
    from most.library.ingest import rebuild_library, set_section_kind
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_toc(tmp / "a.pdf", chapters=SERVICE_BOOK), "Crypto", db, emb, idx)
    rsa = sid_of(db, "RSA")
    assert set_section_kind(db, rsa, "service", emb, idx) is True
    assert chunks_of(db, "RSA") == 0 and index_matches_db(db, idx)
    assert not db.execute("select count(*) from term where section_id = ? and source = 'title'", (rsa,)).fetchone()[0]
    assert not db.execute("select count(*) from edge_sim where a = ? or b = ?", (rsa, rsa)).fetchone()[0]
    rebuild_library(db, emb, idx, lambda *a: None)
    assert db.execute("select kind from section where id = ?", (rsa,)).fetchone()[0] == "service"
    assert chunks_of(db, "RSA") == 0


def test_user_brings_a_service_section_back_and_it_is_chunked_from_the_pdf(env):
    from most.engine.snapshot import load_snapshot
    from most.library.ingest import embed_missing, rebuild_library, set_section_kind
    from most.library.search import search_chunks
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_toc(tmp / "a.pdf", chapters=SERVICE_BOOK), "Crypto", db, emb, idx)
    back = sid_of(db, "Index")
    assert set_section_kind(db, back, "content", emb, idx) is True
    assert chunks_of(db, "Index") > 0 and index_matches_db(db, idx)
    assert db.execute("select count(*) from term where section_id = ? and source = 'title'", (back,)).fetchone()[0]
    embed_missing(db, emb, idx, lambda *a: None)  # the title rule no longer drops it
    rebuild_library(db, emb, idx, lambda *a: None)
    assert chunks_of(db, "Index") > 0 and index_matches_db(db, idx)
    snap = load_snapshot(db, idx)
    hits = search_chunks("Index", snap, emb, k=50)
    assert "Index" in {snap.titles[snap.chunk_section_idx[h.index]] for h in hits}


def test_reset_kind_returns_the_section_to_the_title_rule(env):
    from most.library.ingest import set_section_kind
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_toc(tmp / "a.pdf", chapters=SERVICE_BOOK), "Crypto", db, emb, idx)
    index_id, rsa = sid_of(db, "Index"), sid_of(db, "RSA")
    set_section_kind(db, index_id, "content", emb, idx)
    set_section_kind(db, rsa, "service", emb, idx)
    set_section_kind(db, index_id, None, emb, idx)
    set_section_kind(db, rsa, None, emb, idx)
    assert chunks_of(db, "Index") == 0 and chunks_of(db, "RSA") > 0 and index_matches_db(db, idx)
    assert {r[0] for r in db.execute("select kind from section")} == {None}


def test_marking_service_drops_the_model_markup_but_keeps_user_terms(env):
    from most.library.ingest import refresh_library, set_section_kind
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_toc(tmp / "a.pdf", chapters=SERVICE_BOOK), "Crypto", db, emb, idx)
    rsa, dh = sid_of(db, "RSA"), sid_of(db, "Diffie-Hellman")
    mark_done(db, "RSA", "RSA encrypts with a public exponent.")
    refresh_library(db, emb, idx)
    assert rsa in set(idx.load("summary_ids").tolist())
    db.execute("insert into term(section_id, term, weight, source, origin) values (?, 'modulus', 1, 'model', 'modulus')", (rsa,))
    db.execute("insert into term(section_id, term, weight, source, origin) values (?, 'my word', 2, 'user', null)", (rsa,))
    db.execute("insert into section_topic values (?, 'keys')", (rsa,))
    db.execute("insert into edge_sim(a, b, kind, weight) values (?, ?, 'prereq', 1)", (rsa, dh))
    db.execute("insert into edge_sim(a, b, kind, weight) values (?, ?, 'same_method', 1)", (dh, rsa))
    db.commit()
    set_section_kind(db, rsa, "service", emb, idx)
    row = db.execute("select markup, summary from section where id = ?", (rsa,)).fetchone()
    assert row["markup"] == "none" and not row["summary"]
    assert [tuple(r) for r in db.execute("select term, source from term where section_id = ?", (rsa,))] == [("my word", "user")]
    assert not db.execute("select count(*) from section_topic where section_id = ?", (rsa,)).fetchone()[0]
    assert not db.execute("select count(*) from edge_sim where a = ? or b = ?", (rsa, rsa)).fetchone()[0]
    assert rsa not in set(idx.load("summary_ids").tolist())


def test_set_section_kind_rejects_unknown_kind_and_section(env):
    from most.library.ingest import set_section_kind
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_toc(tmp / "a.pdf", chapters=SERVICE_BOOK), "Crypto", db, emb, idx)
    with pytest.raises(ValueError):
        set_section_kind(db, sid_of(db, "RSA"), "appendix", emb, idx)
    with pytest.raises(LookupError):
        set_section_kind(db, 9999, "service", emb, idx)
    assert {r[0] for r in db.execute("select kind from section")} == {None}


def test_set_section_kind_with_embed_server_down_saves_the_choice_and_catches_up(env, monkeypatch):
    from most.library.ingest import refresh_library, set_section_kind
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_toc(tmp / "a.pdf", chapters=SERVICE_BOOK), "Crypto", db, emb, idx)
    review = sid_of(db, "Chapter Review")

    def down(*a, **k):
        raise ModelError("embed: server unreachable")
    monkeypatch.setattr(emb, "embed_docs", down)
    assert set_section_kind(db, review, "content", emb, idx) is False
    assert db.execute("select kind from section where id = ?", (review,)).fetchone()[0] == "content"
    assert chunks_of(db, "Chapter Review") > 0
    monkeypatch.undo()
    assert refresh_library(db, emb, idx) is True  # embeds the new chunks on the next refresh
    assert index_matches_db(db, idx)


# ---------- chunks are cut at headings, not at page breaks (P9) ----------

TREES = "2.2 Balanced Search Trees and Their Rotations"


def chunk_texts(db, title):
    return [r[0] for r in db.execute("select c.text from chunk c join section s on s.id = c.section_id "
                                     "where s.title = ? order by c.id", (title,))]


def test_chunks_are_cut_at_the_heading_not_at_the_page_break(env):
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_shared_pages(tmp / "t.pdf"), "DS", db, emb, idx)
    assert "Collisions end the story" in " ".join(chunk_texts(db, "2.1 Hash Tables"))
    assert "Collisions" not in " ".join(chunk_texts(db, TREES))
    assert chunk_texts(db, TREES)[0].startswith("2.2 Balanced Search Trees")
    first = db.execute("select c.text, c.page from chunk c join section s on s.id = c.section_id "
                       "where s.title = '2.3 Graph Traversal' order by c.id").fetchone()
    assert first["text"].startswith("2.3 Graph Traversal") and first["page"] == 3


def test_a_section_ends_on_the_page_where_its_text_ends(env):
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_shared_pages(tmp / "t.pdf"), "DS", db, emb, idx)
    pages = {r[0]: (r[1], r[2]) for r in db.execute("select title, page_from, page_to from section")}
    assert pages["2.1 Hash Tables"] == (1, 2)          # its last paragraphs are on page 2, above 2.2
    assert pages[TREES] == (2, 3)
    assert pages["2.3 Graph Traversal"] == (3, 3)
    assert pages["2.4 Topological Sorting"] == (3, 4)


def test_a_section_brought_back_is_cut_as_at_ingest(env):
    from most.library.ingest import set_section_kind
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_shared_pages(tmp / "t.pdf"), "DS", db, emb, idx)
    before = chunk_texts(db, TREES)
    set_section_kind(db, sid_of(db, TREES), "service", emb, idx)
    assert chunk_texts(db, TREES) == []
    set_section_kind(db, sid_of(db, TREES), None, emb, idx)
    assert chunk_texts(db, TREES) == before and index_matches_db(db, idx)


def test_chunks_and_book_terms_share_the_section_bounds(env):
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_book_terms(tmp / "ds.pdf"), "DS", db, emb, idx)
    assert "uses pop and returns it" in " ".join(chunk_texts(db, "1.1 Stacks"))
    assert "pop" not in " ".join(chunk_texts(db, "1.2 Queues")).split()
    terms = {r[0]: r[1] for r in db.execute("select term, s.title from term join section s on s.id = section_id "
                                           "where term.source = 'book'")}
    assert terms["pop"] == "1.1 Stacks"


def test_rechunk_replaces_page_cut_chunks_and_then_changes_nothing(env):
    from most.library.ingest import rechunk_material
    db, emb, idx, tmp = env
    mid = ingest_pdf(pf.with_shared_pages(tmp / "t.pdf"), "DS", db, emb, idx)
    want = chunk_texts(db, TREES)
    trees = sid_of(db, TREES)
    db.execute("delete from chunk where section_id = ?", (trees,))  # a library cut by pages, before P9
    db.execute("insert into chunk(section_id, page, text, tokens) values (?, 2, ?, 9)",
               (trees, "Collisions end the story of hashing " + want[0]))
    db.execute("update section set page_to = 2 where id = ?", (trees,))
    db.commit()
    assert rechunk_material(db, mid) == 1
    assert chunk_texts(db, TREES) == want
    assert db.execute("select page_to from section where id = ?", (trees,)).fetchone()[0] == 3
    others = db.execute("select id from chunk where section_id != ? order by id", (trees,)).fetchall()
    assert rechunk_material(db, mid) == 0                                   # nothing left to change
    assert db.execute("select id from chunk where section_id != ? order by id", (trees,)).fetchall() == others


def test_a_task_above_a_heading_on_a_shared_page_belongs_to_the_previous_section(env):
    import pymupdf

    from most.library.markup_service import collect_tasks
    db, emb, idx, tmp = env
    doc = pymupdf.open()
    p1 = doc.new_page()
    pf._runs(p1, 72, [("4.1 Loops", 1)], 16)
    for i in range(5):
        pf._runs(p1, 110 + 16 * i, [(f"A loop repeats its body while the condition holds, line {i}.", 0)])
    p2 = doc.new_page()
    pf._runs(p2, 72, [("Exercise 4.1 Sum the numbers from one to ten with a loop.", 0)])
    pf._runs(p2, 300, [("4.2 Recursion", 1)], 16)
    pf._runs(p2, 340, [("Exercise 4.2 Compute a factorial without a loop.", 0)])
    for i in range(4):
        pf._runs(p2, 360 + 16 * i, [(f"A recursive function calls itself on a smaller input, line {i}.", 0)])
    doc.set_toc([[1, "4.1 Loops", 1], [1, "4.2 Recursion", 2]])
    path = tmp / "loops.pdf"
    doc.save(path)
    mid = ingest_pdf(path, "Programming", db, emb, idx)
    collect_tasks(db, mid)
    got = {r[0]: r[1] for r in db.execute("select t.label, s.title from task t join section s on s.id = t.section_id")}
    assert got == {"Exercise 4.1": "4.1 Loops", "Exercise 4.2": "4.2 Recursion"}


def test_a_task_heading_that_is_its_sections_heading_belongs_to_that_section_and_a_continuation_is_no_new_task(env):
    # The owner's Russian GBS homework (2026-12-11): every page opens with «Задание N. …» as the section heading in
    # large type, and a task that runs on opens the next page with «Задание N. … (продолжение)».
    import pymupdf

    from most.library.markup_service import collect_tasks
    db, emb, idx, tmp = env
    doc = pymupdf.open()
    # Built-in PDF fonts have no Cyrillic: the same layout in English (the Russian words: tests/unit/test_homework.py)
    for title in ("Task 1. Wait", "Task 1. Wait (continued)", "Task 2. Priority Queue"):
        page = doc.new_page()
        page.insert_text((72, 70), title, fontname="helv", fontsize=17)
        for i in range(6):
            page.insert_text((72, 110 + 16 * i), f"Write the program and explain what it prints, line {i}.", fontsize=10)
    path = tmp / "sheet.pdf"
    doc.save(path)
    mid = ingest_pdf(path, "OS", db, emb, idx)
    db.execute("update material set homework = 1 where id = ?", (mid,))
    collect_tasks(db, mid)
    got = [tuple(r) for r in db.execute("select t.label, t.page, s.title from task t join section s on s.id = t.section_id "
                                        "order by t.page")]
    assert got == [("Task 1", 1, "Task 1. Wait"), ("Task 2", 3, "Task 2. Priority Queue")]


class RecordingEmbedder(FakeEmbedder):
    """Remembers the section title each document vector was asked for (the header of the embedding)."""

    def __init__(self):
        super().__init__()
        self.titles = []

    def embed_docs(self, texts, titles, subjects=None, materials=None):
        self.titles.extend(titles)
        return super().embed_docs(texts, titles, subjects, materials)


def chunk_titles(db, mid):
    return {t for (t,) in db.execute("select distinct s.title from chunk c join section s on s.id = c.section_id "
                                     "where s.material_id = ?", (mid,))}


def test_a_leaf_keeps_its_parents_and_they_go_into_the_embedding_title(tmp_path):
    db, emb = open_db(tmp_path / "most.db"), RecordingEmbedder()
    mid = ingest_pdf(pf.nested_script(tmp_path / "s.pdf"), "Operating Systems", db, emb,
                     VectorIndex(tmp_path, emb.model_id))
    paths = dict(db.execute("select title, path from section where material_id = ?", (mid,)).fetchall())
    assert paths["Definition"] == "Grundlagen › Rechensysteme" and paths["Prozesse"] == "Grundlagen"
    assert "Grundlagen › Rechensysteme › Definition" in emb.titles
    assert db.execute("select title from material where id = ?", (mid,)).fetchone()[0] == \
        "Grundlagen: Betriebssysteme und Systemsoftware"


def test_margin_notes_back_matter_and_a_section_without_text_give_no_chunks(env):
    db, emb, idx, tmp = env
    mid = ingest_pdf(pf.nested_script(tmp / "s.pdf"), "Operating Systems", db, emb, idx)
    assert chunk_titles(db, mid) == {"Definition", "Struktur von Rechensystemen", "Prozesse"}
    texts = " ".join(t for (t,) in db.execute("select text from chunk"))
    assert "Kirill" not in texts and "Out winter" not in texts


def test_slide_deck_cover_repeated_agenda_and_closing_slide_give_no_chunks(env):
    db, emb, idx, tmp = env
    mid = ingest_pdf(pf.slide_deck(tmp / "d.pdf"), "IT Security", db, emb, idx)
    assert chunk_titles(db, mid) == {"Landkarte für heute: der Lebenszyklus", "Wie entsteht ein Zertifikat?",
                                     "Wo liegt der private Schlüssel?", "Wem vertraut der Browser?"}
    assert db.execute("select title from material where id = ?", (mid,)).fetchone()[0] == "IT-Sicherheit (IN0042)"


def test_the_user_can_bring_a_repeated_slide_back(env):
    from most.library.ingest import set_section_kind
    db, emb, idx, tmp = env
    ingest_pdf(pf.slide_deck(tmp / "d.pdf"), "IT Security", db, emb, idx)
    sid = db.execute("select id from section where title = 'Wo sind wir? Schritt 4'").fetchone()[0]
    set_section_kind(db, sid, "content", emb, idx)
    assert count_where(db, sid) > 0


def count_where(db, sid):
    return db.execute("select count(*) from chunk where section_id = ?", (sid,)).fetchone()[0]


def test_german_emphasis_and_article_phrases_are_not_book_terms(env):
    db, emb, idx, tmp = env
    ingest_pdf(pf.nested_script(tmp / "s.pdf"), "Operating Systems", db, emb, idx)
    terms = {t for (t,) in db.execute("select term from term where source = 'book'")}
    assert {"Rechensystem", "Schnittstelle", "Informationsverarbeitung", "Kernel Mode", "preemptive"} <= terms
    assert not terms & {"steuert", "ein Programm", "Kirill", "Informati-onsverarbeitung", "sehr flexibel",
                        "nicht unterbrochen"}


def test_bold_dates_and_phrases_on_slides_are_not_book_terms(env):
    db, emb, idx, tmp = env
    ingest_pdf(pf.slide_deck(tmp / "d.pdf"), "IT Security", db, emb, idx)
    terms = {t for (t,) in db.execute("select term from term where source = 'book'")}
    assert "Root Store" in terms
    assert not terms & {"jeden Namen", "20. September 2011", "gehackt wurde der Prozess", "nicht ausgelesen"}


def test_a_chapter_under_the_preface_gives_no_chunks_and_no_terms(env):
    db, emb, idx, tmp = env
    mid = ingest_pdf(pf.with_preface(tmp / "p.pdf"), "Data Structures", db, emb, idx)
    assert chunk_titles(db, mid) == {"1.1 Stacks"}
    terms = {t for (t,) in db.execute("select term from term where source = 'book'")}
    assert "stack" in terms and "Link to Learning" not in terms


def test_rechunk_fills_missing_parents_and_reembeds_those_sections(env):
    from most.library.ingest import rechunk_material
    db, emb, idx, tmp = env
    mid = ingest_pdf(pf.nested_script(tmp / "s.pdf"), "Operating Systems", db, emb, idx)
    before = {r[0] for r in db.execute("select id from chunk")}
    db.execute("update section set path = ''")  # a library ingested before paths were kept
    db.commit()
    assert rechunk_material(db, mid) == 3
    assert db.execute("select path from section where title = 'Definition'").fetchone()[0] == "Grundlagen › Rechensysteme"
    assert not before & {r[0] for r in db.execute("select id from chunk")}  # new chunks: embedded again
    assert rechunk_material(db, mid) == 0


def test_a_summary_is_embedded_again_when_its_section_path_changes(tmp_path):
    from most.library.ingest import embed_summaries
    db, emb = open_db(tmp_path / "most.db"), RecordingEmbedder()
    idx = VectorIndex(tmp_path, emb.model_id)
    ingest_pdf(pf.nested_script(tmp_path / "s.pdf"), "Operating Systems", db, emb, idx)
    db.execute("update section set summary = 'Was ein Rechensystem ist.', markup = 'done' where title = 'Definition'")
    db.commit()
    embed_summaries(db, emb, idx, lambda *a: None)
    emb.titles.clear()
    embed_summaries(db, emb, idx, lambda *a: None)
    assert emb.titles == []
    db.execute("update section set path = 'Grundlagen' where title = 'Definition'")
    db.commit()
    embed_summaries(db, emb, idx, lambda *a: None)
    assert emb.titles == ["Grundlagen › Definition"]


def test_a_section_left_without_chunks_by_rechunk_loses_its_markup(env):
    from most.library.ingest import rechunk_material
    db, emb, idx, tmp = env
    mid = ingest_pdf(pf.with_preface(tmp / "p.pdf"), "Data Structures", db, emb, idx)
    about = db.execute("select id from section where title = 'About OpenStax'").fetchone()[0]
    db.execute("insert into chunk(section_id, page, text, tokens) values (?, 1, 'About OpenStax ...', 3)", (about,))
    db.execute("update section set summary = 'OpenStax publishes free books.', markup = 'done' where id = ?", (about,))
    db.execute("insert into term(section_id, term, weight, source) values (?, 'OpenStax', 1.0, 'model')", (about,))
    db.commit()  # as a library cut and marked up before the preface rule
    assert rechunk_material(db, mid) == 1
    assert tuple(db.execute("select summary, markup from section where id = ?", (about,)).fetchone()) == ("", "none")
    assert db.execute("select count(*) from term where section_id = ? and source = 'model'", (about,)).fetchone()[0] == 0


def test_tasks_found_again_drop_the_ones_no_longer_found_but_keep_what_the_person_marked(env):
    from most.library.homework import TaskDraft
    from most.library.markup_store import save_tasks
    db, emb, idx, tmp = env
    mid = ingest_pdf(pf.with_toc(tmp / "sheet.pdf"), "OS", db, emb, idx)
    with db:
        save_tasks(db, mid, (TaskDraft("Task 1", 1), TaskDraft("Task 1", 2), TaskDraft("Task 2", 3)))
        db.execute("update task set status = 'done', marked_by = 'user' where label = 'Task 2'")
    with db:  # a better reading: task 1 once (page 2 was its continuation), task 2 no longer found
        save_tasks(db, mid, (TaskDraft("Task 1", 1),))
    got = sorted(tuple(r) for r in db.execute("select label, page, status from task where material_id = ?", (mid,)))
    assert got == [("Task 1", 1, "todo"), ("Task 2", 3, "done")]
