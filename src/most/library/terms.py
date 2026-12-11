"""Term dictionary — stage 1 of the search (docs/3-architecture.md, section 4).

A term's weight is how specific it is: idf across the library's sections times how rare
it is in everyday English, German and Russian (wordfreq; the most everyday of the three counts).
A weak term alone never makes a hook.
"""
from __future__ import annotations

import math
from collections import defaultdict

import ahocorasick
from wordfreq import zipf_frequency

from most.engine.types import TermHit
from most.words import LANGS, TITLE_STOP, fold_map, normal, words


def title_terms(title: str) -> list[str]:
    ws = words(title)
    out: list[str] = []
    for n in (1, 2, 3):
        for i in range(len(ws) - n + 1):
            gram = ws[i:i + n]
            if gram[0] in TITLE_STOP or gram[-1] in TITLE_STOP:
                continue
            if n == 1 and len(gram[0]) < 3:
                continue
            t = " ".join(gram)
            if t not in out:
                out.append(t)
    return out


def term_weight(term: str, df: int, n_sections: int) -> float:
    idf = 1.0 if n_sections <= 1 else math.log(n_sections / max(df, 1)) / math.log(n_sections)
    # how everyday the term's rarest word is, in whichever of English, German, Russian uses it most
    zipf = min((max(zipf_frequency(w, lang) for lang in LANGS) for w in term.split()), default=0.0)
    rarity = min(1.0, max(0.0, (6.0 - zipf) / 4.0))
    return max(0.0, min(1.0, idf)) * rarity


class Dictionary:
    """Terms are shown as written in the title (one form, lower case) and matched folded: «Parseval’s» finds
    «parseval's», «GAUSSSCHE» finds «gaußsche», «свертка» finds «свёртка» (docs/bugs.md #16-18). Hit offsets point
    into the text as given."""

    def __init__(self, automaton, entries: dict[str, list[tuple[int, float]]]):
        self._a = automaton
        self.entries = entries  # term -> [(section_id, weight)]

    @classmethod
    def build(cls, rows: list[tuple], n_sections: int) -> "Dictionary":
        """rows: (term, section_id) or (term, section_id, weight). A weight given (not None) is kept as it is — the
        person set it by hand (docs/bugs.md #49); otherwise the weight follows from how specific the term is."""
        shown: dict[str, str] = {}  # folded -> the first way it was written
        sections: dict[str, set[int]] = defaultdict(set)
        fixed: dict[tuple[str, int], float] = {}
        for term, sid, *given in rows:
            t = normal(term).strip().lower()
            if t:
                key = fold_map(t)[0]
                shown.setdefault(key, t)
                sections[key].add(sid)
                if given and given[0] is not None:
                    fixed[(key, sid)] = float(given[0])
        entries = {shown[key]: [(sid, fixed.get((key, sid), term_weight(shown[key], len(sids), n_sections)))
                                for sid in sorted(sids)]
                   for key, sids in sections.items()}
        a = ahocorasick.Automaton()
        for key, t in shown.items():
            a.add_word(key, (len(key), t))
        if entries:
            a.make_automaton()
        return cls(a if entries else None, entries)

    def find(self, text: str) -> list[TermHit]:
        if not self._a or not text:
            return []
        low, pos = fold_map(text)
        spans = []
        for end_idx, (size, t) in self._a.iter(low):
            start, end = end_idx - size + 1, end_idx + 1
            if (start > 0 and low[start - 1].isalnum()) or (end < len(low) and low[end].isalnum()):
                continue
            spans.append((pos[start], pos[end], t))
        spans.sort(key=lambda s: (-(s[1] - s[0]), s[0]))
        taken: list[tuple[int, int, str]] = []
        for s in spans:
            if all(s[1] <= o[0] or s[0] >= o[1] for o in taken):
                taken.append(s)
        taken.sort()
        return [TermHit(t, sid, w, a, b) for a, b, t in taken for sid, w in self.entries[t]]
