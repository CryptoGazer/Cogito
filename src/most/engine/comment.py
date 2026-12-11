"""The comment beside a hook: 1-2 sentences on how the post meets the chapter (M8, docs/4-dev-plan.md).

The overlay shows at once with the section's quote; the comment comes after and replaces it. No role, no answer,
a timeout or an empty answer: the quote stays. The page and the chapter's number come from the data (the panel's
crumbs), never from the model. Comments are cached in memory only - the post is the person's feed.
"""
from __future__ import annotations

import hashlib
import re
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Literal

from most.models.client import ModelError

# First and constant: the server's prefix cache keeps it between calls.
SYSTEM = (
    "You write the short note an attentive tutor shows next to a social media post the student is looking at, "
    "pointing to the chapter of their own course material where the post's topic is explained.\n"
    "Write 1-2 short sentences, English, plain text, at most 35 words in total. Say what the post touches and what the chapter "
    "makes clear about it. Refer only to the given excerpts; never invent facts. Do not mention page or section "
    "numbers, do not greet, do not use quotes, lists or Markdown."
)

_THINK = re.compile(r"<think>.*?</think>", re.S)
_LABEL = re.compile(r"^(comment|note|answer)\s*:\s*", re.I)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def comment_prompt(post: str, path: str, summary: str, excerpt: str, max_bytes: int = 6000) -> list[dict]:
    """The system message (constant) and the data; the excerpt, then the summary, are cut to fit max_bytes."""
    head = f"Post:\n{post.strip()}\n\nChapter: {path.strip()}\n"
    room = max_bytes - len(SYSTEM.encode()) - len(head.encode()) - 64
    summary = _cut(summary.strip(), max(0, room // 3))
    excerpt = _cut(excerpt.strip(), max(0, room - len(summary.encode())))
    user = head + (f"\nWhat the chapter covers:\n{summary}\n" if summary else "") + \
        (f"\nExcerpt from the chapter:\n{excerpt}\n" if excerpt else "")
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


def _cut(text: str, max_bytes: int) -> str:
    raw = text.encode()
    if len(raw) <= max_bytes:
        return text
    cut = raw[:max_bytes].decode(errors="ignore")
    return cut[:cut.rfind(" ")].rstrip() + "…" if " " in cut else cut


def clean_comment(text: str, max_chars: int = 280) -> str:
    """At most two sentences, no reasoning, quotes, labels or Markdown; "" when nothing is left to show."""
    t = _THINK.sub("", text or "")
    t = t.split("</think>")[-1]  # an unclosed reasoning block: the answer is after it
    t = re.sub(r"[*_`#>]+", "", t)
    t = " ".join(t.split()).strip()
    t = _LABEL.sub("", t).strip().strip('"“”«»\'').strip()
    sentences = _SENTENCE.split(t)[:2] if t else []
    t = " ".join(sentences)
    if len(t) > max_chars and len(sentences) == 2 and len(sentences[0]) <= max_chars:
        t = sentences[0]  # a whole first sentence, not one cut mid-word on the overlay
    if len(t) > max_chars:
        cut = t[:max_chars]
        t = cut[:cut.rfind(" ")].rstrip(",;: ") + "…" if " " in cut else cut
    return t


@dataclass(frozen=True)
class Comment:
    text: str
    source: Literal["model", "none"]
    reason: str = ""
    ms: int = 0


class Commenter:
    """The comment role behind a small in-memory cache keyed by (section, chunk, the post's hash)."""

    def __init__(self, client, size: int = 256):
        self.client = client  # a ModelClient with a "comment" role, or None
        self.size = size
        self._cache: OrderedDict[tuple, Comment] = OrderedDict()

    def comment(self, post: str, path: str, summary: str, excerpt: str, key: tuple) -> Comment:
        if self.client is None:
            return Comment("", "none", "no comment role")
        k = (*key, hashlib.sha1(post.encode()).hexdigest())
        if k in self._cache:
            self._cache.move_to_end(k)
            return self._cache[k]
        t0 = time.perf_counter()
        try:
            text = clean_comment(self.client.chat("comment", comment_prompt(post, path, summary, excerpt)))
        except ModelError as e:
            return Comment("", "none", str(e), int((time.perf_counter() - t0) * 1000))
        ms = int((time.perf_counter() - t0) * 1000)
        out = Comment(text, "model", "", ms) if text else Comment("", "none", "empty answer", ms)
        if text:
            self._cache[k] = out
            while len(self._cache) > self.size:
                self._cache.popitem(last=False)
        return out
