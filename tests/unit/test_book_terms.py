"""Approach 3 of the markup speed-up: the book's own terms without a model — defined terms set in bold
inside the text and the chapter's Key Terms list (docs/reviews/2026-12-10-markup-speed-bench.md)."""
import pymupdf
import pytest

from most.library.book_terms import book_terms, save_book_terms, split_term
from most.library.ingest import ingest_pdf, set_section_kind
from most.models.fake import FakeEmbedder
from most.store.db import open_db
from most.store.index import VectorIndex
from tests.unit import pdf_factory as pf

SECTIONS = [(1, "1.1 Stacks", 1, 1, False), (2, "1.2 Queues", 2, 2, False), (3, "Chapter Review", 3, 3, True)]


@pytest.fixture
def book(tmp_path):
    with pymupdf.open(pf.with_book_terms(tmp_path / "ds.pdf")) as doc:
        yield book_terms(doc, SECTIONS)


def low(terms):
    return [t.lower() for t in terms]


def every(book):
    return low(t for terms in book.by_section.values() for t in terms)


def test_bold_terms_inside_the_text_belong_to_their_section(book):
    assert low(book.by_section[1])[:4] == ["stack", "push operation", "lifo", "pop"]


def test_text_above_a_heading_on_a_shared_page_belongs_to_the_previous_section(book):
    assert "pop" in low(book.by_section[1]) and "pop" not in low(book.by_section[2])


def test_captions_labels_table_headers_and_everyday_emphasis_are_not_terms(book):
    for noise in ("figure 1.2", "a.", "a", "name", "really", "not a term", "part 1: problem solving", "part 1"):
        assert noise not in every(book)


def test_abbreviation_in_brackets_becomes_its_own_term(book):
    assert low(book.by_section[2])[:2] == ["queue", "fifo"]


def test_words_set_apart_without_a_space_character_stay_apart(book):
    assert "temporal locality" in low(book.by_section[2])


def test_a_bold_term_wrapped_onto_the_next_line_stays_whole(book):
    assert "priority queue" in low(book.by_section[2])
    assert "priority" not in low(book.by_section[2])


def test_key_terms_go_to_the_section_that_defines_or_mentions_them(book):
    assert low(book.glossary[1]) == ["stack", "abstract data type (adt)"]   # bold in 1.1; mentioned in 1.1
    assert low(book.by_section[1])[-2:] == ["abstract data type", "adt"]
    assert low(book.glossary[2]) == ["enqueue"]                             # never bold, mentioned in 1.2
    assert "enqueue" in low(book.by_section[2])
    assert "deque" not in every(book)                                       # mentioned nowhere


def test_service_sections_get_no_terms(book):
    assert book.by_section.get(3, []) == []


def test_split_term():
    assert split_term("computer science (CS)") == ["computer science", "CS"]
    assert split_term("Turing-complete") == ["Turing-complete"]
    assert split_term("sorting (in place)") == ["sorting"]
    assert split_term("“algorithm,”") == ["algorithm"]
    assert split_term("Asynchronous JavaScript and XML (AJAX)") == ["Asynchronous JavaScript and XML", "AJAX"]
    assert split_term("decrement operator (--)") == ["decrement operator"]


@pytest.fixture
def env(tmp_path):
    db = open_db(tmp_path / "most.db")
    emb = FakeEmbedder()
    return db, emb, VectorIndex(tmp_path, emb.model_id), tmp_path


def terms_of(db, title, source="book"):
    return sorted(r[0] for r in db.execute(
        "select term from term join section on section.id=section_id where title=? and term.source=?", (title, source)))


STACKS = ["ADT", "LIFO", "abstract data type", "pop", "push operation", "stack"]
QUEUES = ["FIFO", "enqueue", "priority queue", "queue", "temporal locality"]


def test_ingest_stores_book_terms_for_content_sections(env):
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_book_terms(tmp / "ds.pdf"), "DS", db, emb, idx)
    assert terms_of(db, "1.1 Stacks") == STACKS
    assert terms_of(db, "1.2 Queues") == QUEUES
    assert terms_of(db, "Chapter Review") == []
    weights = [r[0] for r in db.execute("select weight from term where source='book'")]
    assert weights and all(0.0 <= w <= 1.0 for w in weights)


def test_a_title_term_with_the_same_text_wins(env):
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_book_terms(tmp / "ds.pdf"), "DS", db, emb, idx)
    titles = {r[0] for r in db.execute("select lower(term) from term where source='title'")}
    books = {r[0] for r in db.execute("select lower(term) from term where source='book'")}
    assert "stacks" in titles and "stacks" not in books


def test_a_user_edit_of_a_book_term_is_not_brought_back(env):
    db, emb, idx, tmp = env
    path = pf.with_book_terms(tmp / "ds.pdf")
    mid = ingest_pdf(path, "DS", db, emb, idx)
    db.execute("update term set origin=lower(term), term='push', source='user' where term='push operation'")
    db.commit()
    with pymupdf.open(path) as doc:
        save_book_terms(db, mid, doc)
    assert terms_of(db, "1.1 Stacks") == [t for t in STACKS if t != "push operation"]
    assert terms_of(db, "1.1 Stacks", "user") == ["push"]


def test_book_terms_follow_the_section_kind(env):
    db, emb, idx, tmp = env
    ingest_pdf(pf.with_book_terms(tmp / "ds.pdf"), "DS", db, emb, idx)
    sid = db.execute("select id from section where title='1.2 Queues'").fetchone()[0]
    set_section_kind(db, sid, "service", emb, idx)
    assert terms_of(db, "1.2 Queues") == []
    set_section_kind(db, sid, None, emb, idx)
    assert terms_of(db, "1.2 Queues") == QUEUES


def test_a_fresh_ingest_writes_no_book_term_that_repeats_a_title_term(env):
    """At ingest the title terms are not in the database yet (rebuild_library adds them at the end): the
    book terms must not depend on that order, or a fresh library and `most book-terms` disagree."""
    db, emb, idx, tmp = env
    doc = pymupdf.open()
    page = doc.new_page()
    pf._runs(page, 72, [("2.1 Hash Tables", 1)], 16)
    pf._runs(page, 110, [("A ", 0), ("hash table", 1), (" stores pairs; ", 0), ("hash tables", 1), (" grow.", 0)])
    pf._runs(page, 126, [("Two keys in one bucket are a ", 0), ("collision", 1), (".", 0)])
    for i in range(5):
        pf._runs(page, 142 + 16 * i, [(f"Buckets hold the entries whose keys hash to them, line {i}.", 0)])
    doc.set_toc([[1, "2.1 Hash Tables", 1]])
    path = tmp / "hash.pdf"
    doc.save(path)
    mid = ingest_pdf(path, "DS", db, emb, idx)
    fresh = terms_of(db, "2.1 Hash Tables")
    assert "hash tables" in terms_of(db, "2.1 Hash Tables", "title")
    assert "hash tables" not in [t.lower() for t in fresh]
    with pymupdf.open(path) as d:
        save_book_terms(db, mid, d)
    assert terms_of(db, "2.1 Hash Tables") == fresh


def test_a_term_with_a_typographic_apostrophe_is_stored(env, monkeypatch):
    # OpenStax prints «Kruskal’s algorithm» in bold; the shared word module writes ’ as ' (2026-12-10).
    import most.library.book_terms as bt
    db, emb, idx, tmp = env
    path = pf.with_book_terms(tmp / "ds.pdf")
    mid = ingest_pdf(path, "DS", db, emb, idx)
    real = bt.book_terms

    def with_apostrophe(doc, sections, layout=None):
        found = real(doc, sections, layout)
        first = next(iter(found.by_section))
        found.by_section[first].append("Kruskal’s algorithm")
        return found
    monkeypatch.setattr(bt, "book_terms", with_apostrophe)
    with pymupdf.open(path) as doc:
        save_book_terms(db, mid, doc)
    assert "Kruskal’s algorithm" in terms_of(db, "1.1 Stacks")
