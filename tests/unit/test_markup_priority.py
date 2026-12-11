"""Approach 1 of the markup speed-up: mark up first what the person needs now — the sections they
picked, the one they read, the ones with open tasks, then the rest of that chapter, the prerequisites
the model found, recent reading and the next chapter; the rest of the book in its order after that."""
import pytest

from most.engine.progress import ProgressState
from most.library.markup_jobs import run_markup_job
from most.library.markup_priority import chapters, markup_order
from most.store.db import open_db

OPENSTAX = ["Front matter", "Chapter Outline", "Introduction", "1.1 Bits", "1.2 Bytes", "Chapter Review",
            "Chapter Outline", "Introduction", "2.1 Lists", "2.2 Trees", "2.3 Graphs", "Chapter Review",
            "Chapter Outline", "Introduction", "3.1 Sorting", "3.2 Searching", "Chapter Review"]


@pytest.fixture
def db(tmp_path):
    db = open_db(tmp_path / "most.db")
    db.execute("insert into subject(id, name) values (1, 'CS')")
    db.execute("insert into material(id, subject_id, kind, path, title, file_hash) values (1, 1, 'pdf', 'x', 'x', 'h')")
    for i, title in enumerate(OPENSTAX):
        db.execute("insert into section(id, material_id, title, level, page_from, page_to, ord, source) "
                   "values (?, 1, ?, 2, ?, ?, ?, 'toc')", (i + 1, title, i + 1, i + 1, i))
    db.commit()
    return db


def ids(db, *titles):
    """Section ids by title; a repeated title ("Introduction") is given as 'Introduction#2'."""
    out = []
    for t in titles:
        title, _, n = t.partition("#")
        rows = [r[0] for r in db.execute("select id from section where title=? order by ord", (title,))]
        out.append(rows[int(n or 1) - 1])
    return out


def content(db):
    return ids(db, "Introduction#1", "1.1 Bits", "1.2 Bytes", "Introduction#2", "2.1 Lists", "2.2 Trees",
               "2.3 Graphs", "Introduction#3", "3.1 Sorting", "3.2 Searching")


def state(current=None, picked=(), todo=(), recent=()):
    return ProgressState(current=current, picked=frozenset(picked), todo_task_sections=frozenset(todo),
                         recent=frozenset(recent))


def test_nothing_known_keeps_the_book_order(db):
    assert markup_order(db, content(db), state()) == content(db)


def test_chapters_start_after_the_review_blocks(db):
    ch = chapters(db, 1)
    one, two, three = (ids(db, "Introduction#1", "1.1 Bits", "1.2 Bytes"),
                       ids(db, "Introduction#2", "2.1 Lists", "2.3 Graphs"),
                       ids(db, "Introduction#3", "3.2 Searching"))
    assert len({ch[s] for s in one}) == len({ch[s] for s in two}) == len({ch[s] for s in three}) == 1
    assert len({ch[one[0]], ch[two[0]], ch[three[0]]}) == 3


def test_chapters_follow_the_numbering_when_there_are_no_review_blocks(tmp_path):
    db = open_db(tmp_path / "most.db")
    db.execute("insert into subject(id, name) values (1, 'CS')")
    db.execute("insert into material(id, subject_id, kind, path, title, file_hash) values (1, 1, 'pdf', 'x', 'x', 'h')")
    for i, title in enumerate(["1.1 A", "1.2 B", "2.1 C", "2.2 D", "Chapter 3 E", "3.1 F"]):
        db.execute("insert into section(id, material_id, title, level, page_from, page_to, ord, source) "
                   "values (?, 1, ?, 1, ?, ?, ?, 'toc')", (i + 1, title, i + 1, i + 1, i))
    ch = chapters(db, 1)
    assert ch[1] == ch[2] != ch[3] == ch[4] != ch[5] == ch[6]


def test_chapters_without_any_signal_are_blocks_of_five(tmp_path):
    db = open_db(tmp_path / "most.db")
    db.execute("insert into subject(id, name) values (1, 'CS')")
    db.execute("insert into material(id, subject_id, kind, path, title, file_hash) values (1, 1, 'pdf', 'x', 'x', 'h')")
    for i in range(12):
        db.execute("insert into section(id, material_id, title, level, page_from, page_to, ord, source) "
                   "values (?, 1, ?, 1, ?, ?, ?, 'pages')", (i + 1, f"Pages {i}", i + 1, i + 1, i))
    ch = chapters(db, 1)
    assert len({ch[i] for i in range(1, 6)}) == 1 and ch[5] != ch[6] and ch[10] != ch[11]


def test_reading_a_section_brings_its_chapter_then_the_next_chapter_forward(db):
    trees, = ids(db, "2.2 Trees")
    assert markup_order(db, content(db), state(current=trees)) == ids(
        db, "2.2 Trees", "2.3 Graphs", "Introduction#2", "2.1 Lists",       # the chapter: forward, then back
        "Introduction#3", "3.1 Sorting", "3.2 Searching",                   # the next chapter
        "Introduction#1", "1.1 Bits", "1.2 Bytes")                          # the rest, in book order


def test_picked_first_then_current_and_open_tasks(db):
    sorting, bytes_, lists = ids(db, "3.1 Sorting", "1.2 Bytes", "2.1 Lists")
    order = markup_order(db, content(db), state(current=bytes_, picked={sorting}, todo={lists}))
    assert order[:3] == [sorting, bytes_, lists]


def test_prerequisites_found_by_the_model_and_recent_reading_come_before_other_chapters(db):
    trees, bits, searching = ids(db, "2.2 Trees", "1.1 Bits", "3.2 Searching")
    db.execute("insert into edge_sim(a, b, kind, weight) values (?, ?, 'prereq', 1)", (trees, bits))
    db.commit()
    order = markup_order(db, content(db), state(current=trees, recent={searching}))
    chapter = ids(db, "2.2 Trees", "2.3 Graphs", "Introduction#2", "2.1 Lists")
    assert order[:4] == chapter
    assert order[4:6] == [bits, searching]
    assert order[6:] == ids(db, "Introduction#3", "3.1 Sorting", "Introduction#1", "1.2 Bytes")


def test_only_pending_sections_are_returned(db):
    trees, graphs = ids(db, "2.2 Trees", "2.3 Graphs")
    assert markup_order(db, [graphs], state(current=trees)) == [graphs]


def test_the_worker_asks_for_the_order_again_before_every_section():
    calls, asked = [], []

    def prioritize(remaining):
        asked.append(list(remaining))
        return sorted(remaining, reverse=len(asked) > 1)  # the person moved on after the first section

    run_markup_job([1, 2, 3, 4], process=calls.append, report=lambda u: None, prioritize=prioritize)
    assert calls == [1, 4, 3, 2]
    assert asked[0] == [1, 2, 3, 4] and asked[1] == [2, 3, 4]
