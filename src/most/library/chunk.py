"""Chunking inside one section (docs/3-architecture.md, section 3, step 3).

Tokens are estimated as words × 1.3 — no tokenizer dependency. A chunk never crosses
its section; it carries the page of its first word.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

TOKENS_PER_WORD = 1.3
_HYPHEN_BREAK = re.compile(r"(\w)-\n(\w)")
# An image credit in a caption: "(attribution: Copyright Rice University, OpenStax, under CC BY NC-SA 4.0
# license)" under every figure of a textbook, "(Quelle: ...)", "(источник: ...)". Not the text.
_CREDIT = re.compile(r"\s*\((?:data source|image source|photo credit|credits?(?:\s+\w)?|attribution|bildquelle|quelle|"
                     r"источник|фото)\s*:[^()]{0,400}\)", re.IGNORECASE)


@dataclass(frozen=True)
class ChunkDraft:
    page: int
    text: str
    tokens: int


def est_tokens(text: str) -> int:
    return round(len(text.split()) * TOKENS_PER_WORD)


def chunk_section(pages: list[tuple[int, str]], target: int = 350, overlap: int = 50) -> list[ChunkDraft]:
    words: list[tuple[int, str]] = []
    for page, text in pages:
        for w in _CREDIT.sub("", _HYPHEN_BREAK.sub(r"\1\2", text)).split():
            words.append((page, w))
    if not words:
        return []
    size = max(1, round(target / TOKENS_PER_WORD))
    step = max(1, size - round(overlap / TOKENS_PER_WORD))
    out = []
    for start in range(0, len(words), step):
        part = words[start:start + size]
        text = " ".join(w for _, w in part)
        out.append(ChunkDraft(part[0][0], text, est_tokens(text)))
        if start + size >= len(words):
            break
    return out
