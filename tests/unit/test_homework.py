import json
import unittest
from importlib.util import find_spec
from unittest.mock import Mock

from most.library.homework import HomeworkLine, HomeworkPage, TaskDraft, extract_tasks, read_homework_pages
from most.library.markup import MarkupError
from tests.unit.test_markup import ScriptedChat


class TestHomework(unittest.TestCase):
    def test_extracts_numbered_headings_in_document_order_and_ignores_mentions(self):
        client = ScriptedChat()
        pages = [
            HomeworkPage(1, (HomeworkLine("See Problem 7 for a worked example."), HomeworkLine("Problem 1: Find the roots.")), 12),
            HomeworkPage(2, (HomeworkLine("Exercise 2.1 — Show your work."), HomeworkLine("Problem 7a.")), 14),
        ]

        tasks = extract_tasks(pages, client=client)

        self.assertEqual(
            tasks,
            (
                TaskDraft("Problem 1", 1, section_id=12),
                TaskDraft("Exercise 2.1", 2, section_id=14),
                TaskDraft("Problem 7a", 2, section_id=14),
            ),
        )
        self.assertFalse(client.calls)

    def test_recognizes_supported_localized_headings(self):
        # «Задание 1. Wait» heads every task of a Russian GBS homework (owner's sheet, 2026-12-11); «Task 2» English ones
        for heading in ("Aufgabe 3", "\u0417\u0430\u0434\u0430\u0447\u0430 5", "\u0417\u0430\u0434\u0430\u043d\u0438\u0435 1", "Task 2"):
            with self.subTest(heading=heading):
                tasks = extract_tasks([HomeworkPage(1, (HomeworkLine(heading),))])
                self.assertEqual(tasks, (TaskDraft(heading, 1),))

    def test_a_continued_task_is_not_a_new_task(self):
        for heading in ("\u0417\u0430\u0434\u0430\u043d\u0438\u0435 1. Wait (\u043f\u0440\u043e\u0434\u043e\u043b\u0436\u0435\u043d\u0438\u0435)",
                        "Aufgabe 2 (Fortsetzung)", "Problem 3 (continued)", "Task 4 (cont.)"):
            with self.subTest(heading=heading):
                self.assertEqual(extract_tasks([HomeworkPage(1, (HomeworkLine(heading),))]), ())

    def test_recognizes_a_heading_split_across_adjacent_lines(self):
        lines = (
            HomeworkLine("Problem", (10, 10, 30, 20), block=1),
            HomeworkLine("2. Expand the matrix.", (10, 21, 100, 34), block=1),
            HomeworkLine("Exercise", block=2),
            HomeworkLine("3 other examples are given.", block=3),
        )

        self.assertEqual(
            extract_tasks([HomeworkPage(3, lines)]),
            (TaskDraft("Problem 2", 3, bbox=(10, 10, 100, 34)),),
        )

    def test_pdf_adapter_provides_page_and_line_geometry(self):
        page1, page2 = Mock(), Mock()
        page1.get_text.return_value = {"blocks": []}
        bbox = (72, 80, 190, 94)
        page2.get_text.return_value = {
            "blocks": [
                {"type": 1},
                {"type": 0, "lines": [{"spans": [{"text": "Problem 1: Find the roots."}], "bbox": bbox}]},
            ]
        }

        tasks = extract_tasks(read_homework_pages([page1, page2], section_by_page={2: 42}))

        self.assertEqual(tasks, (TaskDraft("Problem 1", 2, section_id=42, bbox=bbox),))

    @unittest.skipUnless(find_spec("pymupdf"), "PyMuPDF is required to exercise a real PDF page")
    def test_extracts_a_task_from_a_generated_pdf(self):
        import pymupdf

        with pymupdf.open() as pdf:
            page = pdf.new_page()
            page.insert_text((72, 90), "Exercise 2.1: Find the roots.")
            [task] = extract_tasks(read_homework_pages(pdf, section_by_page={1: 42}))

        self.assertEqual((task.label, task.page, task.section_id), ("Exercise 2.1", 1, 42))
        self.assertIsNotNone(task.bbox)
        self.assertAlmostEqual(task.bbox[0], 72)

    def test_model_fallback_orders_located_tasks_by_source_position(self):
        client = ScriptedChat('{"tasks": [{"label": "Bonus", "page": 1}, {"label": "Warm-up", "page": 1}]}')
        pages = [HomeworkPage(1, (HomeworkLine("Warm-up : Find the roots."), HomeworkLine("Bonus: Show your work.")))]

        self.assertEqual([task.label for task in extract_tasks(pages, client=client)], ["Warm-up", "Bonus"])

    def test_model_fallback_uses_source_geometry_where_available(self):
        response = {"tasks": [{"label": "Warm-up", "page": 2}, {"label": "Bonus challenge", "page": 2}]}
        client = ScriptedChat(json.dumps(response))
        bbox = (10, 20, 90, 30)
        pages = [HomeworkPage(2, (HomeworkLine("Warm-up: Solve the quadratic.", bbox),), 18)]

        self.assertEqual(
            extract_tasks(pages, client=client),
            (TaskDraft("Warm-up", 2, section_id=18, bbox=bbox), TaskDraft("Bonus challenge", 2, section_id=18)),
        )
        self.assertEqual(client.calls[0][0], "setup")

    def test_model_fallback_rejects_an_unknown_page(self):
        response = '{"tasks": [{"label": "Warm-up", "page": 10}]}'
        client = ScriptedChat(response, response)

        with self.assertRaisesRegex(MarkupError, "page"):
            extract_tasks([HomeworkPage(1, (HomeworkLine("Try a warm-up."),))], client=client)

        self.assertEqual(len(client.calls), 2)
