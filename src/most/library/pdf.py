"""PDF: text-layer check and section structure (docs/3-architecture.md, section 3, steps 1–2).

Sections are leaves: the deepest TOC entries, a flat list in reading order, each with the titles of the
entries above it (its path: "Grundlagen", "Rechensysteme" for "Definition"). Pages are 1-based.
page_to here is only a first guess (the page before the next section's first page); where a section's
text really begins and ends on a shared page is found by its heading in layout.py, and ingest stores the
last page that text reaches.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

import pymupdf

NO_TEXT_LAYER = "This PDF has no text layer. Run OCR on it first (e.g. OCRmyPDF) and upload again."
EMPTY_PAGE_CHARS = 50
MAX_EMPTY_SHARE = 0.30
WINDOW = 5
HEADING_RATIO = 1.2

# Front/back matter and end-of-chapter review blocks, in the languages of the target users. Such a
# section stays in the structure (the reader shows it) but gets no chunks: an index or a chapter
# review resembles every topic a little and would steal hooks, search hits and markup time from the
# sections that explain things. Generic textbook conventions, not tied to any particular book.
# pdflatex sets ä as the accent and the letter: the text layer says «L¨ange», «¨Ubersicht» (docs/bugs.md #73). Only a
# diaeresis right before a vowel is joined; an acute (´) is left alone, it often stands for an apostrophe («it´s»).
_SPLIT_UMLAUT = re.compile("\u00a8([aeiouyAEIOUY\u0131])")


def join_umlauts(text: str) -> str:
    """«L¨ange» -> «Länge», «¨Ubersicht» -> «Übersicht», «na¨ıve» -> «naïve»; anything else stays as it is."""
    if "\u00a8" not in text:
        return text
    return _SPLIT_UMLAUT.sub(lambda m: unicodedata.normalize("NFC", m.group(1).replace("\u0131", "i") + "\u0308"), text)


SERVICE_TITLES = frozenset({
    # en
    "index", "subject index", "author index", "contents", "table of contents", "brief contents",
    "list of figures", "list of tables", "list of listings", "listings", "list of abbreviations", "abbreviations",
    "agenda", "questions", "any questions", "q&a", "thank you", "thanks",
    "preface", "foreword", "acknowledgments", "acknowledgements", "about the author", "about the authors",
    "about this book", "copyright", "title page", "dedication", "glossary", "references", "bibliography",
    "further reading", "suggested reading", "works cited", "answer key", "answers to selected exercises",
    "solutions to selected exercises", "chapter review", "review questions", "conceptual questions",
    "key terms", "key concepts", "key equations", "chapter summary", "summary",
    "chapter outline", "outline", "learning objectives", "front matter",
    # de
    "inhalt", "inhaltsverzeichnis", "vorwort", "register", "stichwortverzeichnis", "sachverzeichnis",
    "sachregister", "literaturverzeichnis", "literatur", "quellenverzeichnis", "glossar", "danksagung",
    "impressum", "über den autor", "über die autoren", "lösungen", "zusammenfassung",
    "wiederholungsfragen", "kontrollfragen", "schlüsselbegriffe",
    "abbildungsverzeichnis", "tabellenverzeichnis", "abkürzungsverzeichnis", "abkürzungen", "listingverzeichnis",
    "organisatorisches", "gliederung", "fragen", "noch fragen", "vielen dank", "danke",
    # ru
    "содержание", "оглавление", "предисловие", "указатель", "предметный указатель", "алфавитный указатель",
    "именной указатель", "список литературы", "литература", "библиография", "глоссарий", "словарь терминов",
    "благодарности", "об авторе", "об авторах", "ответы", "ответы к упражнениям", "вопросы для повторения",
    "контрольные вопросы", "вопросы для самопроверки", "ключевые термины", "краткое содержание", "резюме",
    "итоги главы", "вопросы", "спасибо за внимание", "список сокращений", "список иллюстраций",
})
# "1.5 ", "Chapter 3 ", "IV. ", "Глава 2: " — numbering in front of a title.
_TITLE_PREFIX = re.compile(
    r"^(?:(?:chapter|part|unit|kapitel|teil|глава|часть|раздел)\s+)?"
    r"(?:\d+(?:\.\d+)*|[ivxlcdm]+(?=[\s.:)]))?[\s.:)\-–—]*", re.IGNORECASE)


def is_service_title(title: str) -> bool:
    """True for front/back matter and review blocks (Index, Contents, Chapter Review, Содержание, ...)."""
    full = " ".join(title.casefold().split()).strip(" .:?!")
    return full in SERVICE_TITLES or _TITLE_PREFIX.sub("", full, count=1).strip(" .:?!") in SERVICE_TITLES


@dataclass(frozen=True)
class SectionDraft:
    title: str
    level: int
    page_from: int
    page_to: int
    source: str  # toc | headings | pages
    path: tuple[str, ...] = ()  # titles of the TOC entries above this leaf, outermost first


def check_text_layer(doc: pymupdf.Document) -> tuple[bool, float]:
    n = doc.page_count
    if n == 0:
        return False, 1.0
    empty = sum(1 for page in doc if len(page.get_text().strip()) < EMPTY_PAGE_CHARS)
    share = empty / n
    return share < MAX_EMPTY_SHARE, share


def _close(starts: list[tuple], n_pages: int, source: str) -> list[SectionDraft]:
    """starts: (title, level, first page[, path]) in order -> sections covering the whole document."""
    starts = sorted(starts, key=lambda s: s[2])
    if starts and starts[0][2] > 1:
        starts.insert(0, ("Front matter", starts[0][1], 1))
    out = []
    for i, (title, level, p, *path) in enumerate(starts):
        nxt = starts[i + 1][2] if i + 1 < len(starts) else n_pages + 1
        out.append(SectionDraft(title, level, p, max(p, nxt - 1), source, tuple(path[0]) if path else ()))
    return out


def _page_lines(page: pymupdf.Page) -> list[tuple[float, str]]:
    """(size, text) of every text line of a page, in reading order."""
    out = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            spans = [s for s in line["spans"] if s["text"].strip()]
            if spans:
                out.append((round(max(s["size"] for s in spans), 1),
                            join_umlauts(" ".join(s["text"].strip() for s in spans))))
    return out


def _back_matter(doc: pymupdf.Document, after: int) -> list[tuple[str, int, int]]:
    """Back matter the table of contents leaves out (a LaTeX script lists only its chapters): a page after the
    last TOC entry that opens with a service heading ("Listings", "Literaturverzeichnis") starts a section of its
    own, so the last chapter does not run on into it."""
    pages = [(pno, _page_lines(doc[pno - 1])) for pno in range(after + 1, doc.page_count + 1)]
    sizes: Counter[float] = Counter()
    for _pno, lines in pages:
        for size, text in lines:
            sizes[size] += len(text)
    if not sizes:
        return []
    body = sizes.most_common(1)[0][0]
    out = []
    for pno, lines in pages:
        for size, text in lines[:3]:
            if size >= body * HEADING_RATIO and is_service_title(text):
                out.append((text, 1, pno, ()))
                break
    return out


# A LaTeX colour left in a bookmark by \textcolor{blue!70}{...}: "blue!70confidentially", "red!50!blackintegrity".
_LATEX_COLOR = re.compile(r"\b(?:red|green|blue|cyan|magenta|yellow|black|gray|white|darkgray|lightgray|brown|lime|"
                          r"olive|orange|pink|purple|teal|violet)(?:!\d{1,3})+(?:!(?:red|green|blue|cyan|magenta|"
                          r"yellow|black|gray|white))?")


def _bookmark_title(title: str) -> str:
    return " ".join(_LATEX_COLOR.sub("", title).split())


def _from_toc(doc: pymupdf.Document) -> list[SectionDraft]:
    toc = [(lvl, join_umlauts(_bookmark_title(title)), max(1, page)) for lvl, title, page, *_ in doc.get_toc(simple=False)
           if _bookmark_title(title) and page >= 1]
    leaves, above = [], []  # above: (level, title) of the open entries over the current one
    for i, (lvl, t, p) in enumerate(toc):
        while above and above[-1][0] >= lvl:
            above.pop()
        if i + 1 < len(toc) and toc[i + 1][0] > lvl:
            above.append((lvl, t))
        else:
            leaves.append((t, lvl, p, tuple(title for _lvl, title in above)))
    if not leaves:
        return []
    return _close(leaves + _back_matter(doc, max(p for _t, _l, p, _path in leaves)), doc.page_count, "toc")


def _from_headings(doc: pymupdf.Document) -> list[SectionDraft]:
    lines = []  # (page, size, text)
    sizes: Counter[float] = Counter()
    for pno, page in enumerate(doc, start=1):
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                spans = [s for s in line["spans"] if s["text"].strip()]
                if not spans:
                    continue
                text = join_umlauts(" ".join(s["text"].strip() for s in spans))
                size = round(max(s["size"] for s in spans), 1)
                lines.append((pno, size, text))
                sizes[size] += len(text)
    if not sizes:
        return []
    body = sizes.most_common(1)[0][0]
    heads, seen_pages = [], set()
    for pno, size, text in lines:
        if size >= body * HEADING_RATIO and 3 <= len(text) <= 120 and pno not in seen_pages:
            heads.append((text, 1, pno))
            seen_pages.add(pno)
    return _close(heads, doc.page_count, "headings") if len(heads) >= 2 else []


# A PDF title field that names no document: LaTeX templates, Word, slide exports.
GENERIC_TITLES = frozenset({
    "skript", "script", "slides", "folien", "lecture notes", "notes", "vorlesung", "lecture", "handout",
    "übung", "exercise", "exercises", "presentation", "präsentation", "untitled", "document", "dokument",
    "titel", "title", "präsentation1", "presentation1", "mitschrift", "konspekt", "конспект", "лекция",
})
_WORD = re.compile(r"[^\W\d_]{3,}")
_QUOTES = "«»„“”\"'‹›‚‘’"


def _generic(title: str) -> bool:
    t = " ".join(title.casefold().split()).strip(" .:-–—" + _QUOTES)
    return (not t or t in GENERIC_TITLES or t.endswith((".pdf", ".docx", ".pptx", ".tex"))
            or t.startswith(("microsoft word", "microsoft powerpoint")))


def _cover_title(doc: pymupdf.Document) -> str:
    """The title printed on the first page: its largest lines. A generic word there ("Skript") gives way to
    a quoted course name further down the cover, or to the next largest lines. A first page in one size is
    running text, not a cover: no title."""
    lines = [(size, text) for size, text in _page_lines(doc[0]) if _WORD.search(text)]
    chars = Counter()
    for size, text in lines:
        chars[size] += len(text)
    body = chars.most_common(1)[0][0] if chars else 0.0
    quoted = [t for _s, t in lines if t[:1] in _QUOTES and not _generic(t)]
    for size in sorted({size for size, _t in lines if size >= 1.15 * body}, reverse=True):
        group = [text for s, text in lines if s == size]
        title = " ".join(t for t in ([t for t in group if t in quoted] or group) if not _generic(t))
        if not title and quoted:  # "Skript" on top: the course name in quotes below it
            title = quoted[0]
        if title:
            return " ".join(title.strip(_QUOTES + " ").split())[:150]
    return ""


def document_title(doc: pymupdf.Document, fallback: str) -> str:
    """The material's name. The PDF title field only when it names this document: not generic, and its words on
    the first pages (a cover that is a picture cannot say otherwise). Else the cover's title; else the file name."""
    meta = " ".join(((doc.metadata or {}).get("title") or "").split())
    first = " ".join(doc[i].get_text() for i in range(min(2, doc.page_count))).casefold()
    if meta and not _generic(meta):
        words = _WORD.findall(meta.casefold())
        seen = set(_WORD.findall(first))
        if not seen or (words and sum(w in seen for w in words) >= 0.8 * len(words)):
            return meta
    cover = _cover_title(doc) if doc.page_count else ""
    if cover:
        return cover
    if meta and not _generic(meta):
        return meta
    return " ".join(re.split(r"[_\s]+", fallback)).strip() or fallback


def _windows(n_pages: int) -> list[SectionDraft]:
    return [SectionDraft(f"Pages {a}–{min(a + WINDOW - 1, n_pages)}", 1, a, min(a + WINDOW - 1, n_pages), "pages")
            for a in range(1, n_pages + 1, WINDOW)]


def extract_sections(doc: pymupdf.Document) -> list[SectionDraft]:
    return _from_toc(doc) or _from_headings(doc) or _windows(doc.page_count)
