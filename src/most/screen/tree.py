"""Card texts from the browser's accessibility tree (option 2, docs/4-dev-plan.md «Очередь 2026-12-11», item 6).

On a YouTube grid every card's title link carries the exact, full title and its rect on screen - Firefox gives them
all in one cached query of 120-230 ms (docs/test-results.md, spike 10г), where the VLM needs 5-13 s for the same
grid and still misses or garbles some. Such a screen needs neither the VLM nor OCR for its text; a screen without a
tree reader, or a tree that gives nothing (Chrome without accessibility on), goes the picture way as before.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from most.live.kind import Screen
from most.screen.items import Box, ScreenItem

Rect = tuple[int, int, int, int]          # left, top, right, bottom - screen pixels
Link = tuple[str, Rect, str | None]        # a link's accessible name, its rect, its address (None: not given)

TREE_SCREENS = frozenset({("youtube", "grid")})   # screens whose cards are read from the tree
CARD_PATHS = ("/watch", "/shorts/")                # a YouTube card links to its video; channels to /@..., menus elsewhere
MIN_WORDS = 3                                      # no addresses: menus, chips and channel names are 1-2 words
HOME = frozenset({"Home", "Главная", "Startseite"})  # no addresses: links in the side menu's column are the menu
_LENGTH = re.compile(r"(?:\s+\d+\s+(?:hours?|minutes?|seconds?),?)+$")   # «… 1 hour, 5 minutes» after a title


def _title(name: str) -> str:
    return _LENGTH.sub("", " ".join(name.split())).rstrip(",")


def _card_link(href: str) -> bool:
    return urlsplit(href).path.startswith(CARD_PATHS)


def card_items(links: list[Link], content: Rect) -> list[ScreenItem]:
    """The cards on the visible page, boxes in frame pixels (the frame is the page content, its corner at
    `content`'s). A card is a link to a video or a Short; a browser that gives no link addresses: a link of 3+ words
    outside the side menu. The links of one card (its picture, its title) make one box around them all."""
    cl, ct, cr, cb = content
    by_address = any(href for _, _, href in links)
    menu_right = None if by_address else max((r[2] for n, r, _ in links if n.strip() in HOME), default=None)
    boxes: dict[str, Rect] = {}
    for name, (l, t, r, b), href in links:
        text = _title(name)
        if r <= l or b <= t or r <= cl or l >= cr or b <= ct or t >= cb:   # empty or off the visible page
            continue
        if by_address:
            if not (href and _card_link(href)) or not text:
                continue
        elif len(text.split()) < MIN_WORDS or (menu_right is not None and r <= menu_right + 8):
            continue
        box = (max(l, cl), max(t, ct), min(r, cr), min(b, cb))
        old = boxes.get(text)
        boxes[text] = box if old is None else (min(old[0], box[0]), min(old[1], box[1]),
                                                max(old[2], box[2]), max(old[3], box[3]))
    return [ScreenItem(text_seen=text, kind="video", box=Box(x0 - cl, y0 - ct, x1 - x0, y1 - y0))
            for text, (x0, y0, x1, y1) in boxes.items()]


def tree_items(screen: Screen, links: list[Link] | None, content: Rect | None) -> list[ScreenItem] | None:
    """The screen's items from the tree, or None when this screen is not read from the tree."""
    if (screen.app, screen.kind) not in TREE_SCREENS or links is None or content is None:
        return None
    return card_items(links, content)
