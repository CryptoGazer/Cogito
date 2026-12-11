"""One frame, start to end (docs/3-architecture.md, section 4; M4, T4.4).

frame -> card texts from the browser's accessibility tree, when the screen has them (option 2): no VLM, no OCR
      -> VLM items (the frame is sent small, boxes come back in frame pixels) -> boxes tightened by OCR lines
      -> VLM failed or late: OCR lines -> blocks -> items
      -> the engine scores every item as a post, the strongest evidence wins (Engine.evaluate_screen).

The frame stays in memory: it is encoded for the VLM in a buffer and never written to disk (owner, 2026-12-10).
"""
from __future__ import annotations

import dataclasses
import io
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from most.engine.pipeline import Engine
from most.engine.progress import ProgressState
from most.engine.score import History
from most.engine.types import ScreenDecision
from most.models.client import ModelError
from most.screen.items import Box, ScreenItem
from most.screen.ocr import Line, blocks, refine_boxes

Describe = Callable[[bytes, int, int], list[ScreenItem]]  # (JPEG bytes, width, height) -> items in those pixels
Read = Callable[[object], list[Line]]                     # PIL image -> OCR lines in its pixels


@dataclass(frozen=True)
class FrameResult:
    items: tuple[ScreenItem, ...]
    source: str                      # "tree" | "vlm" | "ocr" | "none"
    screen: ScreenDecision | None    # None when nothing was seen
    error: str | None = None         # why the VLM path was not taken
    timings: dict[str, float] = field(default_factory=dict)  # seconds per step


def _small(image, max_side: int) -> tuple[bytes, int, int, float]:
    """The frame as JPEG at most `max_side` px on its long side; the factor back to frame pixels."""
    w, h = image.size
    k = min(1.0, max_side / max(w, h))
    small = image if k == 1.0 else image.resize((round(w * k), round(h * k)))
    buf = io.BytesIO()
    small.convert("RGB").save(buf, format="JPEG", quality=85)
    return buf.getvalue(), small.size[0], small.size[1], 1.0 / k


def _scale(item: ScreenItem, f: float) -> ScreenItem:
    if item.box is None or f == 1.0:
        return item
    b = item.box
    return dataclasses.replace(item, box=Box(round(b.x * f), round(b.y * f), round(b.w * f), round(b.h * f)))


def analyze_frame(image, engine: Engine, state: ProgressState, *, vlm: Describe | None = None,
                  ocr: Read | None = None, max_side: int = 1280, history: History = (), now: float = 0.0,
                  dwell_s: float = 0.0, tree: list[ScreenItem] | None = None) -> FrameResult:
    """Screen items of one frame and the engine's decision on the screen. `tree`: the cards read from the browser's
    accessibility tree at the moment of the frame (screen/tree.py); when there are any, the picture is not looked at."""
    timings: dict[str, float] = {}
    items: list[ScreenItem] | None = None
    source, error = "none", None
    lines: list[Line] | None = None

    if tree:
        items, source, vlm, ocr = list(tree), "tree", None, None

    if vlm is not None:
        t = time.perf_counter()
        data, w, h, back = _small(image, max_side)
        try:
            items = [_scale(i, back) for i in vlm(data, w, h)]
            source = "vlm"
        except ModelError as e:
            error = str(e)
        timings["vlm"] = time.perf_counter() - t

    if ocr is not None and (items is None or items):
        t = time.perf_counter()
        lines = ocr(image)
        timings["ocr"] = time.perf_counter() - t
        if items is None:
            items, source = blocks(lines, *image.size), "ocr"
        else:
            items = refine_boxes(items, lines)

    items = items or []
    screen = None
    if items:
        t = time.perf_counter()
        posts = [i.to_post(dwell_s=dwell_s, ts=now, source=source) for i in items]
        screen = engine.evaluate_screen(posts, state, history, now)
        timings["engine"] = time.perf_counter() - t
    return FrameResult(tuple(items), source, screen, error, timings)
