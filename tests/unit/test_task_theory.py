"""The query for «Find related theory» is the exercise itself, not its heading (review 2026-12-11): in the owner's
homework the heading «Задание 1: Wait» is a block of its own and the statement follows in the next blocks, so taking
the first block gave queries of 4-21 characters («Wait», «Priority Queue») and weak theory for vague headings."""
import json
import sqlite3

import pymupdf

from most.library.task_theory import task_query

STATEMENT_1 = ("Implement busy waiting with a spin lock and explain why it wastes processor time "
               "compared with passive waiting on a semaphore.")
STATEMENT_2 = "Sort the ready processes with a priority queue and give the order in which they run."


def sheet(path):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 80), "Exercise 1: Wait", fontsize=14)
    page.insert_textbox(pymupdf.Rect(72, 100, 540, 200), STATEMENT_1, fontsize=11)
    page.insert_textbox(pymupdf.Rect(72, 210, 540, 260), "Hint: think about what the processor does meanwhile.", fontsize=11)
    page.insert_text((72, 320), "Exercise 2: Priority Queue", fontsize=14)
    page.insert_textbox(pymupdf.Rect(72, 340, 540, 420), STATEMENT_2, fontsize=11)
    doc.save(path)
    return path


def tasks(tmp_path):
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("create table task (id integer primary key, material_id integer, label text, page integer, bbox text)")
    db.execute("insert into task values (1, 1, 'Exercise 1', 1, ?)", (json.dumps([72, 66, 540, 84]),))
    db.execute("insert into task values (2, 1, 'Exercise 2', 1, ?)", (json.dumps([72, 306, 540, 324]),))
    path = str(sheet(tmp_path / "hw.pdf"))
    rows = db.execute("select t.*, 'pdf' as kind, ? as path from task t order by id", (path,)).fetchall()
    return db, rows


def test_the_query_is_the_whole_exercise_up_to_the_next_one(tmp_path):
    db, (first, second) = tasks(tmp_path)
    q = task_query(db, first)
    assert q.startswith("Wait") and "busy waiting with a spin lock" in q and "Hint: think about" in q
    assert "Priority Queue" not in q and "Sort the ready processes" not in q      # the next exercise is not in it
    q2 = task_query(db, second)
    assert q2.startswith("Priority Queue") and "Sort the ready processes" in q2


def test_the_query_stays_bounded(tmp_path):
    db, (first, _) = tasks(tmp_path)
    assert len(task_query(db, first)) <= 1200
