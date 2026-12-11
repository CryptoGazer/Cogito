"""Homework tasks linked to the course's chapters (owner, 2026-12-11): each task's own text is searched in the
chapters of the same subject's scripts and books; the nearest sections, with their scores, are the task's links."""
import numpy as np

from most.library.homework import HomeworkLine, HomeworkPage
from most.library.homework_links import nearest_sections, task_texts


def line(text, y):
    return HomeworkLine(text, (50.0, y, 400.0, y + 10))


def test_a_task_runs_from_its_heading_to_the_next_one_across_pages():
    pages = (
        HomeworkPage(1, (line("Sheet 5", 20), line("Exercise 1", 100), line("Let X be Poisson.", 115),
                         line("Exercise 2", 300), line("Show Markov's inequality.", 315))),
        HomeworkPage(2, (line("for every a > 0.", 20), line("Exercise 3", 200), line("Compute the variance.", 215))),
    )
    tasks = [(1, (50.0, 100.0, 400.0, 110.0)), (1, (50.0, 300.0, 400.0, 310.0)), (2, (50.0, 200.0, 400.0, 210.0))]
    assert task_texts(pages, tasks) == [
        "Exercise 1 Let X be Poisson.",
        "Exercise 2 Show Markov's inequality. for every a > 0.",
        "Exercise 3 Compute the variance.",
    ]


def test_a_task_without_a_box_takes_its_whole_page():
    pages = (HomeworkPage(1, (line("Exercise 1", 100), line("Toss a coin.", 115))),)
    assert task_texts(pages, [(1, None)]) == ["Exercise 1 Toss a coin."]


def test_nearest_sections_by_their_best_chunk_only_among_allowed():
    chunks = np.array([[1, 0, 0], [0.8, 0.6, 0], [0, 1, 0], [0, 0, 1]], dtype=np.float32)
    chunk_section = np.array([0, 1, 1, 2])
    allowed = np.array([True, True, False])  # section 2 is the homework itself
    q = np.array([[0, 0.6, 0.8], [1, 0, 0]], dtype=np.float32)
    got = nearest_sections(q, chunks, chunk_section, allowed, k=2)
    assert [s for s, _ in got[0]] == [1, 0] and abs(got[0][0][1] - 0.6) < 1e-6
    assert [s for s, _ in got[1]] == [0, 1] and abs(got[1][0][1] - 1.0) < 1e-6


def test_no_allowed_section_gives_no_links():
    chunks = np.eye(2, dtype=np.float32)
    assert nearest_sections(np.eye(2, dtype=np.float32), chunks, np.array([0, 1]), np.array([False, False])) == [[], []]
