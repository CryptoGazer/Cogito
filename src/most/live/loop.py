"""The live loop (M4, T4.6): which window is in front, when to take a frame, which frame the eyes look at.

Everything Windows-specific comes from outside - the foreground window with its address and content rect
(`where`), a frame of the content (`grab`, PrintWindow: works under other windows, nothing on disk), the eyes
(`analyze`) and a clock - so the logic is tested on fakes. Rules (owner, 2026-12-10): only known feeds, and only
while in front; work in front drops everything at once; one frame waits for the eyes, the one looked at longer.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from most.live.kind import Screen, classify
from most.live.trigger import Trigger


@dataclass(frozen=True)
class Foreground:
    hwnd: int
    process: str
    title: str
    url: str | None
    content: tuple[int, int, int, int] | None   # page content rect on screen: left, top, right, bottom


@dataclass
class _Frame:
    frame: Any
    screen: Screen
    taken: float
    dwell: float | None = None   # time on this post until the next scroll; None while still looked at

    def dwell_at(self, now: float) -> float:
        return self.dwell if self.dwell is not None else now - self.taken


class Loop:
    def __init__(self, where: Callable[[], Foreground | None], grab: Callable[[Foreground], Any],
                 analyze: Callable[[Any, Screen], Any], clock: Callable[[], float] = time.monotonic,
                 on_result: Callable[[Any, Screen], None] | None = None,
                 on_screen: Callable[[Screen], None] | None = None):
        self.where, self.grab, self.analyze, self.clock, self.on_result = where, grab, analyze, clock, on_result
        self.on_screen = on_screen
        self.trigger = Trigger()
        self.analyze_now = True          # False while the eyes are busy (the real loop runs them in a thread)
        self._best: _Frame | None = None  # waits for the eyes
        self._last: _Frame | None = None  # the newest frame, still being looked at

    @property
    def waiting(self) -> Any:
        best = self._pick(self.clock(), remove=False)
        return best.frame if best else None

    def scrolled(self) -> None:
        now = self.clock()
        self.trigger.scroll(now)
        if self._last is not None and self._last.dwell is None:
            self._last.dwell = now - self._last.taken
        self._settle(now)

    def tick(self) -> None:
        now = self.clock()
        fg = self.where()
        screen = classify(fg.process, fg.title, fg.url) if fg else Screen("other")
        if screen != self.trigger.current and self.on_screen:
            self.on_screen(screen)
        self.trigger.screen(screen, now)
        if not screen.eyes:
            self._best = self._last = None   # work or any other window: drop everything at once
            return
        if self.trigger.due(now):
            frame = self.grab(fg)
            if frame is not None:
                if self._last is not None and self._last.dwell is None:
                    self._last.dwell = now - self._last.taken
                self._settle(now)
                self._last = _Frame(frame, screen, now)
        if self.analyze_now:
            pick = self._pick(now, remove=True)
            if pick is not None:
                result = self.analyze(pick.frame, pick.screen)
                if self.on_result:
                    self.on_result(result, pick.screen)

    def _settle(self, now: float) -> None:
        """The last frame, once looked at, competes with the waiting one: the longer look stays."""
        if self._last is not None and self._last.dwell is not None:
            if self._best is None or self._last.dwell > self._best.dwell_at(now):
                self._best = self._last
            self._last = None

    def _pick(self, now: float, remove: bool) -> _Frame | None:
        cands = [f for f in (self._best, self._last) if f is not None]
        if not cands:
            return None
        best = max(cands, key=lambda f: f.dwell_at(now))
        if remove:
            self._best = self._last = None
        return best
