"""The book's own terms, without a model (approach 3 of the markup speed-up,
docs/reviews/2026-12-10-markup-speed-bench.md).

Textbooks print a defined term in bold where they define it, at the size of the running text, and
many end a chapter with a Key Terms list: the term in bold, its definition after it. Both are read
from the PDF in seconds when a book is added, so search has the author's vocabulary long before the
setup model marks the book up. Terms are stored with source 'book'; the model's terms add to them.

A section owns the text from its heading to the next section's heading (layout.py, the same bounds its
chunks are cut by): on a page shared by two sections the lines above the second heading still belong to
the first. A Key Terms list covers the content sections since the previous list (one chapter, or the
whole book for an end glossary); a listed term goes to the section that sets it in bold, else to the one
that mentions it most.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field

import pymupdf

from most.library.layout import Layout, Line, bare, is_heading, lines_within, norm, read_layout, section_bounds
from most.library.markup import clean_terms, source_language
from most.library.terms import Dictionary, title_terms
from most.words import normal

MAX_WORDS = 6
MAX_CHARS = 60
GLOSSARY_HEADINGS = frozenset({
    "key terms", "glossary", "key vocabulary", "vocabulary", "terms to know",
    "schlüsselbegriffe", "glossar", "fachbegriffe",
    "ключевые термины", "глоссарий", "словарь терминов", "основные понятия",
})
_LABEL = re.compile(r"^(?:figure|fig\.|table|example|exercise|step|note|listing|chapter|section|part|unit|"
                    r"abbildung|abb\.|tabelle|beispiel|aufgabe|kapitel|teil|"
                    r"рис\.|рисунок|таблица|пример|задача|глава|часть)\s*\d", re.IGNORECASE)
_BRACKETS = re.compile(r"^(.*?)\s*\(([^()]*)\)\s*$")
_ABBREV = re.compile(r"^[A-ZÄÖÜА-ЯЁ][A-ZÄÖÜА-ЯЁ0-9&/+.-]{1,11}$")
_EDGE = " \t,.;:!?\"'“”‘’«»()[]{}–—*•·"
_EDGE_KEEP_BRACKETS = " \t,.;:!?\"'“”‘’«»–—*•·"
_LETTER_WORD = re.compile(r"[^\W\d_]{2,}")
# Bold that is emphasis, not a defined term: "ein Programm", "the one", and in German, where every noun is
# capitalised, a lowercase word ("steuert").
_DETERMINERS = frozenset({"ein", "eine", "einen", "einem", "einer", "eines", "der", "die", "das", "den", "dem",
                          "des", "jeder", "jede", "jedes", "jeden", "jedem", "kein", "keine", "keinen", "dieser",
                          "diese", "dieses", "diesen", "the", "a", "an", "this", "these", "that", "those", "each",
                          "every"})
_NUMBER = re.compile(r"^\d+\.?$")

@dataclass
class BookTerms:
    by_section: dict[int, list[str]] = field(default_factory=dict)   # content section -> its terms
    glossary: dict[int, list[str]] = field(default_factory=dict)     # content section -> its Key Terms entries


def split_term(raw: str) -> list[str]:
    """'computer science (CS)' -> ['computer science', 'CS']; a bracket that is not an abbreviation is
    dropped; quotes and trailing punctuation go."""
    text = " ".join(raw.split()).strip(_EDGE)
    m = _BRACKETS.match(" ".join(raw.split()).strip(_EDGE_KEEP_BRACKETS))
    if m:
        head, inner = m.group(1).strip(_EDGE), m.group(2).strip(_EDGE)
        out = [head] if head else []
        if _ABBREV.match(inner):
            out.append(inner)
        return out
    return [text] if text else []


def _plausible(term: str) -> bool:
    return (len(term) <= MAX_CHARS and len(term.split()) <= MAX_WORDS and not _LABEL.match(term)
            and bool(_LETTER_WORD.search(term)))


def _german(layout: Layout) -> bool:
    return source_language("\n".join(ln.text for ln in layout.lines)) == "German"


def _emphasis(term: str, german: bool) -> bool:
    """Bold that marks emphasis rather than a term. Everywhere: an article phrase ("ein Programm", "jeden
    Namen") and a date or count ("20. September 2011", "1 Prozent"). In German, where nouns are capitalised,
    a term names a thing: a lowercase German word ("steuert"), a phrase that does not end in a noun ("sehr
    flexibel", "nicht ausgelesen") or has more lowercase words than nouns ("gehackt wurde der Prozess") is
    emphasis. English words in a German text ("preemptive") stay."""
    words = term.split()
    if len(words) > 1 and (words[0].lower() in _DETERMINERS or _NUMBER.match(words[0])):
        return True
    if not german:
        return False
    if len(words) == 1:
        return term.islower() and not _english(term)
    lower = sum(1 for w in words if w[:1].islower())
    return words[-1][:1].islower() or lower > len(words) - lower


def _english(word: str) -> bool:
    from wordfreq import zipf_frequency

    return zipf_frequency(word, "en") > zipf_frequency(word, "de")


def _mentions(term: str, text: str) -> int:
    return len(re.findall(r"(?<!\w)" + re.escape(term) + r"(?:s|es)?(?!\w)", text, re.IGNORECASE))


def book_terms(doc: pymupdf.Document, sections: list[tuple[int, str, int, int, bool]],
               layout: Layout | None = None) -> BookTerms:
    """sections: (id, title, page_from, page_to, service) in reading order. Each section's lines are the
    ones its chunks are cut from (layout.section_bounds)."""
    layout = layout or read_layout(doc)
    body = layout.body
    bounds = section_bounds(layout, [(title, first) for _sid, title, first, _last, _service in sections])
    owned: dict[int, list[Line]] = {sid: lines for (sid, *_), lines in zip(sections, lines_within(layout, bounds))}

    found = BookTerms()
    german = _german(layout)
    for sid, _title, _a, _b, service in sections:
        if service:
            continue
        candidates = [t for ln in owned[sid] if not ln.all_bold for run in ln.bold_runs
                      if _plausible(run) for t in split_term(run)]
        found.by_section[sid] = list(clean_terms(t for t in candidates if _plausible(t) and not _emphasis(t, german))[0])

    covered: list[int] = []
    for sid, _title, _a, _b, service in sections:
        if not service:
            covered.append(sid)
            continue
        entries = _glossary(owned[sid], body)
        if not entries:
            continue
        texts = {c: " ".join(ln.text for ln in owned[c]) for c in covered}
        for entry in entries:
            low = {t.casefold() for t in split_term(entry)}
            home = next((c for c in covered if low & {t.casefold() for t in found.by_section[c]}), None)
            if home is None:
                counts = [(_mentions(t, texts[c]), -k, c) for k, c in enumerate(covered) for t in split_term(entry)]
                best = max(counts, default=(0, 0, None))
                if best[0] == 0:
                    continue
                home = best[2]
                have = {t.casefold() for t in found.by_section[home]}
                found.by_section[home] += [t for t in split_term(entry) if t.casefold() not in have]
            found.glossary.setdefault(home, []).append(entry)
        covered = []
    return found


def _glossary(lines: list[Line], body: float) -> list[str]:
    """The bold entries of a Key Terms / Glossary list inside a service section."""
    out: list[str] = []
    inside = False
    for ln in lines:
        if is_heading(ln, body) and not (ln.starts_bold and not ln.all_bold):
            inside = bare(ln.text) in GLOSSARY_HEADINGS or norm(ln.text) in GLOSSARY_HEADINGS
            continue
        if inside and ln.starts_bold and ln.bold_runs:
            entry = ln.bold_runs[0].strip(_EDGE_KEEP_BRACKETS)
            if _plausible(entry) and entry not in out:
                out.append(entry)
    return out


def save_book_terms(db: sqlite3.Connection, material_id: int, doc: pymupdf.Document,
                    layout: Layout | None = None) -> BookTerms:
    """Replace the material's book terms. A title or user term with the same text wins; a model
    duplicate gives way; a term the user edited (origin) is not brought back. `layout`: the document
    already read by the caller (ingest reads it once for chunks and terms)."""
    from most.library.ingest import is_service

    # A section without chunks (service, or left out as a stub or a repeated slide) has nothing to find: no terms.
    sections = [(sid, title, a, b, is_service(kind, title) or not has) for sid, title, a, b, kind, has in db.execute(
        "select id, title, page_from, page_to, kind, exists(select 1 from chunk c where c.section_id = s.id) "
        "from section s where material_id = ? order by ord, id", (material_id,))]
    found = book_terms(doc, sections, layout)
    ids = [s[0] for s in sections]
    marks = ",".join("?" * len(ids))
    db.execute(f"delete from term where source = 'book' and section_id in ({marks})", ids)
    # A section's own title terms, computed rather than read: at ingest rebuild_library has not stored them yet.
    taken = {(sid, t.casefold()) for sid, title, _a, _b, service in sections if not service for t in title_terms(title)}
    for sid, term, origin, source in db.execute(
            f"select section_id, term, origin, source from term where section_id in ({marks}) "
            f"and source in ('title', 'user')", ids):
        taken.add((sid, term.casefold()))
        if source == "user" and origin:
            taken.add((sid, origin.casefold()))
    rows = [(t, sid) for sid, terms in found.by_section.items() for t in terms if (sid, t.casefold()) not in taken]
    n_sections = db.execute("select count(*) from section").fetchone()[0]
    weights = Dictionary.build(rows, n_sections).entries
    for term, sid in rows:
        w = dict(weights[normal(term).strip().lower()])[sid]  # the dictionary's own key (’ written as ')
        db.execute("delete from term where section_id = ? and source = 'model' and lower(term) = ?",
                   (sid, term.lower()))
        db.execute("insert into term(section_id, term, weight, source, origin) values (?, ?, ?, 'book', ?)",
                   (sid, term, w, term.lower()))
    db.commit()
    return found
