"""When to take a frame, and which one waits for the eyes (docs/3-architecture.md, section 4).

Grid and feed: a frame after a scroll and ~1 s of quiet (the person stopped on a post). Video: after ~2 s on
it, then every ~12 s while it plays. Work or any other window: nothing, at once. One frame waits at a time;
a newer one takes the place only if the person looked at it longer.
"""
from __future__ import annotations

from typing import Any

from most.live.kind import Screen

QUIET_S = 1.0
VIDEO_FIRST_S = 2.0
VIDEO_EVERY_S = 12.0


class Trigger:
    def __init__(self) -> None:
        self.current: Screen | None = None
        self._since = 0.0
        self._last_scroll: float | None = None
        self._next_video: float | None = None

    @property
    def closed(self) -> bool:
        return self.current is None or not self.current.eyes

    def screen(self, s: Screen, now: float) -> None:
        """The active window or its address changed."""
        if s == self.current:
            return
        self.current, self._since, self._last_scroll = s, now, None
        self._next_video = now + VIDEO_FIRST_S if s.eyes and s.kind == "video" else None

    def scroll(self, now: float) -> None:
        if not self.closed:
            self._last_scroll = now

    def due(self, now: float) -> bool:
        """Is it time for a frame? Each stop after a scroll gives one frame; a video, one per period."""
        if self.closed:
            return False
        if self.current.kind == "video":
            if self._next_video is not None and now >= self._next_video:
                self._next_video = now + VIDEO_EVERY_S
                return True
            return False
        if self._last_scroll is not None and now - self._last_scroll >= QUIET_S:
            self._last_scroll = None
            return True
        return False


class Queue:
    """One place: the frame that waits for the eyes. Looked at longer - more interesting."""

    def __init__(self) -> None:
        self._item: Any = None
        self._dwell = -1.0

    def offer(self, item: Any, dwell_s: float) -> None:
        if self._item is None or dwell_s > self._dwell:
            self._item, self._dwell = item, dwell_s

    def take(self) -> Any:
        item, self._item, self._dwell = self._item, None, -1.0
        return item

    def clear(self) -> None:
        self._item, self._dwell = None, -1.0
