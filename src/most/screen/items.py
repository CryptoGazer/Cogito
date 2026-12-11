"""Screen items (docs/3-architecture.md, section 4, «Понимание поста» and «Несколько постов на экране»).

The VLM answers with `items[]`: one item per visible post, video card or message, with an approximate box in
the screenshot's pixels. A reel on the whole screen is one item; a YouTube grid is 6-12. The engine scores each
item as a post (`to_post`); the box is for the overlay highlight, for OCR lines and for the Probe picture.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass

from most.engine.types import Post

KINDS = ("meme", "video", "chat", "ad", "other")


class ItemsError(ValueError):
    """The answer is not a list of screen items: the frame goes the OCR way."""


@dataclass(frozen=True)
class Box:
    x: int
    y: int
    w: int
    h: int

    @property
    def area(self) -> int:
        return self.w * self.h

    def iou(self, other: "Box") -> float:
        ix = max(0, min(self.x + self.w, other.x + other.w) - max(self.x, other.x))
        iy = max(0, min(self.y + self.h, other.y + other.h) - max(self.y, other.y))
        inter = ix * iy
        union = self.area + other.area - inter
        return inter / union if union > 0 else 0.0


@dataclass(frozen=True)
class ScreenItem:
    topic: str = ""
    text_seen: str = ""
    formulas: tuple[str, ...] = ()
    is_educational: bool = False
    kind: str = "other"
    box: Box | None = None

    def to_post(self, dwell_s: float = 0.0, ts: float = 0.0, source: str = "vlm") -> Post:
        return Post(self.text_seen, topic=self.topic, formulas=self.formulas, kind=self.kind, source=source,
                    dwell_s=dwell_s, ts=ts)


def _text(v) -> str:
    return " ".join(str(v).split()) if v is not None else ""


def _box(v, width: int, height: int) -> Box | None:
    try:
        if isinstance(v, dict):
            x, y, w, h = (float(v[k]) for k in ("x", "y", "w", "h"))
        elif isinstance(v, (list, tuple)) and len(v) == 4:
            x, y, w, h = (float(n) for n in v)
        else:
            return None
    except (KeyError, TypeError, ValueError):
        return None
    if not all(math.isfinite(n) for n in (x, y, w, h)):
        return None  # NaN or ±1e400 is no box, not the whole screen (docs/bugs.md #38)
    x0, y0 = max(0.0, x), max(0.0, y)
    x1, y1 = min(float(width), x + w), min(float(height), y + h)
    if x1 <= x0 or y1 <= y0:
        return None
    return Box(round(x0), round(y0), round(x1 - x0), round(y1 - y0))



def _bbox_2d(v, width: int, height: int) -> Box | None:
    """Qwen3-VL's box: [x1, y1, x2, y2], each from 0 to 1000 of the picture - not pixels (docs/bugs.md #61)."""
    if not (isinstance(v, (list, tuple)) and len(v) == 4):
        return None
    try:
        x1, y1, x2, y2 = (float(n) for n in v)
    except (TypeError, ValueError):
        return None
    kx, ky = width / 1000, height / 1000
    return _box([x1 * kx, y1 * ky, (x2 - x1) * kx, (y2 - y1) * ky], width, height)

def _json(raw: str):
    s = (raw or "").strip()
    try:
        return json.loads(s)  # clean JSON first: a ``` inside a caption is not a fence (docs/bugs.md #38)
    except ValueError:
        pass
    fence = re.search(r"```(?:json)?\s*(.*?)```", s, re.S)
    if fence:
        s = fence.group(1).strip()
    for start in (i for i, c in enumerate(s) if c in "{["):  # words before the JSON are tolerated
        try:
            return json.JSONDecoder().raw_decode(s[start:])[0]
        except ValueError:
            continue
    raise ItemsError(f"no JSON in the answer: {s[:120]!r}")


def parse_items(raw: str, width: int, height: int) -> list[ScreenItem]:
    """The VLM's answer as screen items; ItemsError if it is not a list of items."""
    data = _json(raw)
    if isinstance(data, dict):
        if not isinstance(data.get("items"), list):
            raise ItemsError(f"answer has no items list: {str(data)[:120]}")
        data = data["items"]
    if not isinstance(data, list) or any(not isinstance(d, dict) for d in data):
        raise ItemsError(f"items must be objects: {str(data)[:120]}")
    out: list[ScreenItem] = []
    for d in data:
        formulas = d.get("formulas") or ()
        formulas = (formulas,) if isinstance(formulas, str) else tuple(formulas) if isinstance(formulas, list) else ()
        formulas = tuple(f for f in (_text(f) for f in formulas) if f)
        kind = _text(d.get("kind")).lower()
        edu = d.get("is_educational")
        item = ScreenItem(topic=_text(d.get("topic")), text_seen=_text(d.get("text_seen")), formulas=formulas,
                          is_educational=edu is True or (isinstance(edu, str) and edu.lower() in ("yes", "true")),
                          kind=kind if kind in KINDS else "other",
                          box=_bbox_2d(d["bbox_2d"], width, height) if "bbox_2d" in d else _box(d.get("box"), width, height))
        if item.topic or item.text_seen or item.formulas:
            out.append(item)
    if data and not out and not any(k in d for d in data for k in ("topic", "text_seen", "formulas")):
        raise ItemsError(f"items without topic, text_seen or formulas: {str(data[0])[:120]}")  # ask again (#38)
    return out
