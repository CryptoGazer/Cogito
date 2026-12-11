"""Where each section's text lies in its PDF (docs/3-architecture.md, section 3, steps 2–3).

The table of contents gives the page a section starts on, not the place on it, and in a textbook most
sections begin mid-page, under the end of the previous one (66 of 83 in OpenStax "Introduction to
Computer Science"). A section owns the text from its own heading to the next section's heading: the
lines above a heading on a shared page stay with the previous section. Chunks, the book's terms and the
section of a task are all cut by these bounds; nothing else in the library decides where a PDF section
begins.

The heading is looked for on the section's first page by its title: one line, or a title wrapped over
two or three lines of one block, printed larger than the running text or in bold. Of several matches the
largest print wins, so a running header that repeats the title in small type does not move the start.
A section whose heading is not found keeps page bounds, as before: it starts at the top of its first
page, and if that page is where the previous section begins, both keep the rest of it. Text is never
lost; at worst a page is shared.
"""
from __future__ import annotations

import bisect
import re
from collections import Counter
from dataclasses import dataclass
from typing import Sequence

import pymupdf

from most.library.pdf import _TITLE_PREFIX, join_umlauts

SIZE_TOLERANCE = 0.6     # points: a run within this of the body size is running text
SPACE_GAP = 0.15         # a gap wider than this share of the font size between two runs is a space
MAX_TITLE_LINES = 3
# Ligatures come out as letters ("ﬁ" -> "fi"): better words for the embedding model and for terms.
FLAGS = pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_PRESERVE_LIGATURES

Point = tuple[int, float]  # (page, y): y grows down the page, as in PyMuPDF


@dataclass(frozen=True)
class Line:
    page: int
    block: int
    y: float                     # baseline of the first visible run
    size: float
    text: str                    # every run, spaces included: the words of page.get_text()
    bold_runs: tuple[str, ...]   # bold runs at body size, in order (candidate terms)
    starts_bold: bool            # the first visible run is one of them
    all_bold: bool


@dataclass(frozen=True)
class Layout:
    lines: tuple[Line, ...]      # reading order
    body: float                  # size of the running text
    n_pages: int
    slides: bool = False         # most pages are landscape: a slide deck, one heading per page


@dataclass(frozen=True)
class Bounds:
    start: Point
    end: Point                   # exclusive
    found: bool                  # the heading was found on the first page


def _is_bold(span: dict) -> bool:
    font = span["font"].lower()
    return bool(span["flags"] & 16) or any(w in font for w in ("bold", "black", "heavy", "semibold", "demi"))


def _join(spans: list[dict]) -> str:
    """The runs of a line as one text. A run that is only a space is kept; two runs set apart by position
    and not by a space character ("spatial" | "locality") get one."""
    out, last = [], None
    for s in spans:
        text = s["text"]
        if (last is not None and text.strip() and out and not out[-1][-1:].isspace() and not text[:1].isspace()
                and s["bbox"][0] - last["bbox"][2] > SPACE_GAP * s["size"]):
            out.append(" ")
        if text:
            out.append(text)
            if text.strip():
                last = s
    return "".join(out)


MARGIN_MIN_LINES = 20


def _drop_margin_notes(raw: list, body: float) -> list:
    """Notes in the right margin (a reviewer's "Kirill: Link auf Treiber" in a draft script) are not the text:
    a line that starts right of where nearly all body lines end is left out of chunks and terms."""
    ends = sorted(max(s["bbox"][2] for s in visible) for _p, _b, _spans, visible in raw
                  if abs(max(s["size"] for s in visible) - body) <= SIZE_TOLERANCE)
    if len(ends) < MARGIN_MIN_LINES:
        return raw
    edge = ends[int(0.98 * (len(ends) - 1))]
    return [r for r in raw if min(s["bbox"][0] for s in r[3]) <= edge + 1]


RUNNING_BAND = 0.10   # top and bottom share of the page where headers and footers sit
RUNNING_SHARE = 0.40  # a line found there on this share of the pages is a running header or footer
RUNNING_MIN_PAGES = 4


def _drop_running_lines(raw: list, heights: list[float], body: float) -> list:
    """Headers and footers repeated on page after page ("Access for free at openstax.org", a lecture's footer
    with its course and chapter, the university's name on every slide) are not the text. A line in the top or
    bottom band that recurs, digits aside, on RUNNING_SHARE of the pages is left out. So is a line smaller than
    the body text that sits where such lines sit on RUNNING_SHARE of the pages, in the same type: a textbook's
    header names the current chapter or section, so its words change every few pages ("6 • Operating Systems",
    "6.3 • Processes and Concurrency 265"), but its place and type do not."""
    n = len(heights)
    if n < RUNNING_MIN_PAGES:
        return raw

    def key(visible) -> str:
        return re.sub(r"\d+", "#", " ".join("".join(s["text"] for s in visible).lower().split()))

    def in_band(pno, visible) -> bool:
        y0, y1 = min(s["bbox"][1] for s in visible), max(s["bbox"][3] for s in visible)
        h = heights[pno - 1] or 1.0
        return y1 <= RUNNING_BAND * h or y0 >= (1 - RUNNING_BAND) * h

    def slot(visible) -> tuple | None:  # place and type of a line in small print
        first = visible[0]
        if max(s["size"] for s in visible) >= body - SIZE_TOLERANCE:
            return None
        return round(min(s["bbox"][1] for s in visible) / 2), round(first["size"], 1), first["font"]

    pages: dict[str, set[int]] = {}
    slots: dict[tuple, set[int]] = {}
    for pno, _b, _spans, visible in raw:
        if in_band(pno, visible):
            pages.setdefault(key(visible), set()).add(pno)
            if (place := slot(visible)) is not None:
                slots.setdefault(place, set()).add(pno)
    running = {k for k, p in pages.items() if len(p) >= RUNNING_SHARE * n and k.strip("# .")}
    places = {k for k, p in slots.items() if len(p) >= RUNNING_SHARE * n}
    if not running and not places:
        return raw
    return [r for r in raw if not (in_band(r[0], r[3]) and (key(r[3]) in running or slot(r[3]) in places))]


def read_layout(doc: pymupdf.Document) -> Layout:
    """Every text line of the document with its place, size and bold runs; about 10 s for 900 pages."""
    raw = []  # (page, block, spans, visible spans)
    sizes: Counter = Counter()
    for pno, page in enumerate(doc, 1):
        for bno, block in enumerate(page.get_text("dict", flags=FLAGS)["blocks"]):
            for line in block.get("lines", []):
                visible = [s for s in line["spans"] if s["text"].strip()]
                if visible:
                    raw.append((pno, bno, line["spans"], visible))
                    for s in visible:
                        sizes[round(s["size"], 1)] += len(s["text"])
    body = sizes.most_common(1)[0][0] if sizes else 0.0
    raw = _drop_margin_notes(_drop_running_lines(raw, [page.rect.height for page in doc], body), body)

    def term_run(span) -> bool:
        return _is_bold(span) and abs(span["size"] - body) <= SIZE_TOLERANCE

    parsed = []  # [page, block, spans, visible, runs]
    for pno, bno, spans, visible in raw:
        runs, cur, last = [], [], None
        for s in visible:
            if term_run(s):
                # Words set apart by position, not by a space character: "spatial" | "locality".
                if (cur and last is not None and s["bbox"][0] - last["bbox"][2] > SPACE_GAP * s["size"]
                        and not cur[-1].endswith(" ") and not s["text"].startswith(" ")):
                    cur.append(" ")
                cur.append(s["text"])
                last = s
            else:
                if cur:
                    runs.append("".join(cur))
                cur, last = [], None
        if cur:
            runs.append("".join(cur))
        runs = [join_umlauts(" ".join(r.split())) for r in runs]
        prev = parsed[-1] if parsed else None
        # A bold term wrapped onto the next line of the same paragraph: "priority" / "queue".
        if (prev and prev[0] == pno and prev[1] == bno and prev[4] and runs and term_run(prev[3][-1])
                and term_run(visible[0]) and not all(_is_bold(s) for s in prev[3])):
            head, tail = prev[4][-1], runs.pop(0)
            if head.endswith("-") and tail[:1].islower():  # hyphenated at the line end: "Informati-" / "onsverarbeitung"
                prev[4][-1] = head[:-1] + tail
            else:                                          # "Kernel-" / "Level", "priority" / "queue"
                prev[4][-1] = head + ("" if head.endswith("-") else " ") + tail
        parsed.append([pno, bno, spans, visible, runs])
    lines = tuple(Line(pno, bno, visible[0]["origin"][1], max(s["size"] for s in visible), join_umlauts(_join(spans)),
                       tuple(runs), term_run(visible[0]), all(_is_bold(s) for s in visible))
                  for pno, bno, spans, visible, runs in parsed)
    wide = sum(1 for page in doc if page.rect.width > page.rect.height)
    return Layout(lines, body, doc.page_count, slides=wide * 2 > doc.page_count)


def is_heading(line: Line, body: float) -> bool:
    return line.size > body + SIZE_TOLERANCE or line.all_bold


def norm(text: str) -> str:
    return " ".join(text.casefold().split()).strip(" .:")


def bare(text: str) -> str:
    """The title without its numbering: "2.3 Graph Traversal" -> "graph traversal"."""
    return _TITLE_PREFIX.sub("", norm(text), count=1).strip(" .:")


def _heading_y(page_lines: list[Line], title: str, body: float) -> float | None:
    """y of the title's heading on the page: the largest matching print, then the first."""
    want, want_bare = norm(title), bare(title)
    best = None  # (-size, position, y)
    for i, ln in enumerate(page_lines):
        if not is_heading(ln, body):
            continue
        text, size = ln.text, ln.size
        for k in range(i, min(i + MAX_TITLE_LINES, len(page_lines))):
            if k > i:  # a title wrapped onto the next line of the same block
                nxt = page_lines[k]
                if nxt.block != ln.block or not is_heading(nxt, body):
                    break
                head = text.rstrip()
                text = head + ("" if head.endswith("-") else " ") + nxt.text.lstrip()
                size = max(size, nxt.size)
            if norm(text) == want or (want_bare and bare(text) == want_bare):
                if best is None or (-size, i) < best[:2]:
                    best = (-size, i, ln.y)
                break
    return best[2] if best else None


def section_bounds(layout: Layout, sections: Sequence[tuple[str, int]]) -> list[Bounds]:
    """sections: (title, first page) in reading order -> where each one's text begins and ends."""
    by_page: dict[int, list[Line]] = {}
    for ln in layout.lines:
        by_page.setdefault(ln.page, []).append(ln)
    starts: list[tuple[Point, bool]] = []
    for k, (title, first) in enumerate(sections):
        y = _heading_y(by_page.get(first, []), title, layout.body)
        if k == 0:  # nothing before the first section belongs to anyone else
            starts.append(((first, 0.0), y is not None))
        elif y is not None and (first, y) > starts[-1][0]:
            starts.append(((first, y), True))
        else:  # not found, or out of order: the old page bound, never before the previous start
            starts.append((max((first, 0.0), starts[-1][0]), False))
    out = []
    for k, (start, found) in enumerate(starts):
        if k + 1 == len(starts):
            end: Point = (layout.n_pages + 1, 0.0)
        else:
            nxt, nxt_found = starts[k + 1]
            if nxt_found:
                end = nxt
            elif nxt[0] > start[0]:
                end = (nxt[0], 0.0)
            else:  # the next section begins somewhere on this page: this one keeps the rest of it
                end = (start[0] + 1, 0.0)
        out.append(Bounds(start, end, found))
    return out


def lines_within(layout: Layout, bounds: Sequence[Bounds]) -> list[list[Line]]:
    """The lines of each section in reading order. A line may fall in two sections only on a shared page
    whose second heading was not found."""
    order = sorted(range(len(layout.lines)), key=lambda i: (layout.lines[i].page, layout.lines[i].y, i))
    keys = [(layout.lines[i].page, layout.lines[i].y) for i in order]
    out = []
    for b in bounds:
        lo, hi = bisect.bisect_left(keys, b.start), bisect.bisect_left(keys, b.end)
        out.append([layout.lines[i] for i in sorted(order[lo:hi])])
    return out


def page_texts(lines: Sequence[Line]) -> list[tuple[int, str]]:
    """Lines of one section -> (page, text) per page, the input of chunk_section."""
    out: list[tuple[int, list[str]]] = []
    for ln in lines:
        if not out or out[-1][0] != ln.page:
            out.append((ln.page, []))
        out[-1][1].append(ln.text)
    return [(page, "\n".join(texts)) for page, texts in out]


def last_page(lines: Sequence[Line], first: int) -> int:
    return max([first, *(ln.page for ln in lines)])


def section_at(bounds: Sequence[Bounds], page: int, y: float | None) -> int | None:
    """Index of the section whose text is at (page, y); the later one where two share a page. Without a
    position: the last section that starts on or before the page."""
    if y is None:
        idx = [k for k, b in enumerate(bounds) if b.start[0] <= page]
        return idx[-1] if idx else None
    point = (page, y)
    idx = [k for k, b in enumerate(bounds) if b.start <= point < b.end]
    return idx[-1] if idx else None
