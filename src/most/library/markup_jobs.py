"""Run a batch of Library markup work in a caller-owned background worker."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from typing import Literal

from most.library.markup import MarkupError


@dataclass(frozen=True)
class MarkupJobUpdate:
    section_id: int
    state: Literal["working", "done", "error"]
    done: int
    failed: int
    total: int
    error: str | None = None


def run_markup_job(
    pending_section_ids: Iterable[int],
    *,
    active_section_ids: Collection[int] = (),
    process: Callable[[int], None],
    report: Callable[[MarkupJobUpdate], None],
    should_continue: Callable[[], bool] | None = None,
    prioritize: Callable[[list[int]], list[int]] | None = None,
    workers: int = 1,
) -> None:
    """Process each pending section once, preserving order within each priority.

    With prioritize, the order of the remaining sections is asked again each time a section starts
    (markup_priority.markup_order). With workers > 1, that many sections are in flight at once (the
    setup server runs --parallel N); process runs in worker threads, while report, prioritize and
    should_continue are called from this thread only.
    """
    active = frozenset(active_section_ids)
    remaining = sorted(dict.fromkeys(pending_section_ids), key=lambda section_id: section_id not in active)
    total = len(remaining)
    counts = {"done": 0, "failed": 0}

    def finish(section_id: int, exc: BaseException | None) -> None:
        if exc is None:
            counts["done"] += 1
            report(MarkupJobUpdate(section_id, "done", counts["done"], counts["failed"], total))
            return
        counts["failed"] += 1
        # Only validation messages are safe to show. A transport error may contain a server response.
        error = str(exc) if isinstance(exc, MarkupError) else "Section markup failed."
        report(MarkupJobUpdate(section_id, "error", counts["done"], counts["failed"], total, error))

    def start() -> int | None:
        nonlocal remaining
        if not remaining or (should_continue is not None and not should_continue()):
            return None
        if prioritize is not None:
            remaining = list(prioritize(list(remaining))) or remaining
        section_id = remaining.pop(0)
        report(MarkupJobUpdate(section_id, "working", counts["done"], counts["failed"], total))
        return section_id

    if workers <= 1:
        while (section_id := start()) is not None:
            try:
                process(section_id)
            except Exception as exc:
                finish(section_id, exc)
            else:
                finish(section_id, None)
        return

    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="markup-section") as pool:
        running: dict = {}
        stopped = False
        while True:
            while not stopped and len(running) < workers:
                section_id = start()
                if section_id is None:
                    stopped = True
                    break
                running[pool.submit(process, section_id)] = section_id
            if not running:
                return
            finished, _ = wait(running, return_when=FIRST_COMPLETED)
            for future in finished:
                finish(running.pop(future), future.exception())
