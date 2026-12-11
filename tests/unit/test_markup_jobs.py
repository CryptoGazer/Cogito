import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import get_ident

from most.library.markup import MarkupError
from most.library.markup_jobs import run_markup_job


class TestMarkupJobs(unittest.TestCase):
    def test_explicit_retry_processes_only_sections_that_the_caller_resubmits(self):
        initial = []
        retry = []
        processed = []

        def first_attempt(section_id):
            if section_id == 2:
                raise MarkupError("Invalid terms.")

        run_markup_job([1, 2, 3], process=first_attempt, report=initial.append)
        failed = [update.section_id for update in initial if update.state == "error"]
        run_markup_job(failed, process=processed.append, report=retry.append)

        self.assertEqual(processed, [2])
        self.assertEqual((retry[-1].done, retry[-1].failed, retry[-1].total), (1, 0, 1))

    def test_worker_prioritizes_active_sections_and_continues_after_failure(self):
        calls = []
        updates = []

        def process(section_id):
            calls.append(section_id)
            if section_id == 3:
                raise MarkupError("Invalid terms.")

        run_markup_job([1, 3, 2, 4, 3], active_section_ids={3, 4}, process=process, report=updates.append)

        self.assertEqual(calls, [3, 4, 1, 2])
        self.assertEqual(
            [(update.section_id, update.state) for update in updates],
            [
                (3, "working"), (3, "error"), (4, "working"), (4, "done"),
                (1, "working"), (1, "done"), (2, "working"), (2, "done"),
            ],
        )
        self.assertEqual(updates[1].error, "Invalid terms.")
        self.assertEqual((updates[-1].done, updates[-1].failed, updates[-1].total), (3, 1, 4))

    def test_worker_can_run_in_background_and_reports_transport_failure(self):
        main_thread = get_ident()
        worker_threads = []
        updates = []

        def process(section_id):
            worker_threads.append(get_ident())
            if section_id == 1:
                raise TimeoutError("model timed out")

        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(run_markup_job, [1, 2], process=process, report=updates.append).result(timeout=5)

        self.assertTrue(all(thread != main_thread for thread in worker_threads))
        self.assertEqual(updates[1].state, "error")
        self.assertTrue(updates[1].error)
        self.assertEqual((updates[-1].done, updates[-1].failed), (1, 1))


class TestParallelMarkupJobs(unittest.TestCase):
    """Approach 4: the setup server runs --parallel N, the job keeps N sections in flight."""

    def test_workers_keep_several_sections_in_flight(self):
        import threading

        barrier = threading.Barrier(3, timeout=5)  # fails unless three sections run at the same time
        updates = []
        run_markup_job([1, 2, 3, 4, 5, 6], process=lambda sid: barrier.wait(), report=updates.append, workers=3)
        self.assertEqual(sorted(u.section_id for u in updates if u.state == "done"), [1, 2, 3, 4, 5, 6])
        self.assertEqual((updates[-1].done, updates[-1].failed, updates[-1].total), (6, 0, 6))

    def test_reports_come_from_one_thread_and_each_section_works_before_it_finishes(self):
        threads, seen = set(), []

        def report(update):
            threads.add(get_ident())
            seen.append((update.section_id, update.state))

        run_markup_job([1, 2, 3, 4], process=lambda sid: None, report=report, workers=2)
        self.assertEqual(threads, {get_ident()})
        for sid in (1, 2, 3, 4):
            self.assertLess(seen.index((sid, "working")), seen.index((sid, "done")))

    def test_the_next_section_is_chosen_when_a_slot_frees(self):
        asked = []

        def prioritize(remaining):
            asked.append(list(remaining))
            return sorted(remaining, reverse=True)

        calls = []
        run_markup_job([1, 2, 3, 4], process=calls.append, report=lambda u: None, prioritize=prioritize, workers=2)
        self.assertEqual(sorted(calls), [1, 2, 3, 4])
        self.assertEqual(calls[:2], [4, 3])
        self.assertEqual(len(asked), 4)

    def test_failure_of_one_section_does_not_stop_the_others(self):
        updates = []

        def process(sid):
            if sid == 2:
                raise MarkupError("Invalid terms.")

        run_markup_job([1, 2, 3], process=process, report=updates.append, workers=2)
        self.assertEqual((updates[-1].done, updates[-1].failed), (2, 1))
        self.assertIn((2, "error"), [(u.section_id, u.state) for u in updates])

    def test_cancel_stops_starting_new_sections(self):
        calls = []
        running = [True]

        def process(sid):
            calls.append(sid)
            running[0] = False  # the job is cancelled while the first sections run

        run_markup_job([1, 2, 3, 4, 5], process=process, report=lambda u: None,
                       should_continue=lambda: running[0], workers=2)
        self.assertLessEqual(len(calls), 2)
