"""Markup quality against the golden sheet (tests/golden/library/markup_cases.toml): the key terms a
person wrote for each section, and its prerequisites. Used by scripts/bench_markup.py."""
from __future__ import annotations

import re

_LETTERS = re.compile(r"[^\W\d_]+")
_FILLER = frozenset({"minus", "of", "the", "a", "an", "and"})


def _words(text: str) -> list[str]:
    out = []
    for w in _LETTERS.findall(text.casefold()):
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss") and w not in _FILLER:
            w = w[:-1]
        out.append(w)
    return out


def key_term_found(key: str, terms: list[str]) -> bool:
    """The key's words all appear in one model term, or one model term is the key with words left
    out but its last (head) word kept: "ad - bc" for "ad minus bc", not "singular" for "singular matrix"."""
    kw = _words(key)
    content = [w for w in kw if w not in _FILLER] or kw
    for term in terms:
        tw = set(_words(term))
        if set(kw) <= tw or (tw and tw <= set(kw) and kw[-1] in tw and set(content) <= tw | _FILLER):
            return True
    return False


def score_section(markup: dict, golden: dict) -> dict:
    kept = list(markup.get("terms") or [])
    raw = kept + list(markup.get("dropped_terms") or [])
    keys = golden.get("key_terms", [])
    return {
        "key_total": len(keys),
        "key_found": sum(key_term_found(k, kept) for k in keys),
        "key_found_raw": sum(key_term_found(k, raw) for k in keys),
        "raw_terms": len(raw),
        "dropped": len(raw) - len(kept),
        "prereq_ok": set(markup.get("prereq_titles") or []) == set(golden.get("prerequisites", [])),
    }
