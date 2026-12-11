"""OCR: exact boxes for the highlight, and the fallback when the VLM is busy, late or down
(docs/3-architecture.md, section 4, «OCR — подсветка и запасной путь»; M4, T4.3).

Windows OCR reads one language per call and replaces letters of another alphabet with look-alikes of its own:
«Свёртка» comes back from en-US as «CBéPTKa», and «3 days ago» from ru as «З days адо» (bug #31). Each frame is
read in every installed language and, line by line, the reading that makes real words wins (wordfreq).
In the fallback, lines are grouped into blocks by gaps and columns: each block is a screen item.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace

from wordfreq import zipf_frequency

from most.screen.items import Box, ScreenItem
from most.words import LANGS

OCR_LANGS = ("en-US", "ru", "de-DE")


@dataclass(frozen=True)
class Line:
    text: str
    box: Box


def _union(boxes) -> Box:
    boxes = list(boxes)
    x0, y0 = min(b.x for b in boxes), min(b.y for b in boxes)
    x1, y1 = max(b.x + b.w for b in boxes), max(b.y + b.h for b in boxes)
    return Box(x0, y0, x1 - x0, y1 - y0)


# ---------------------------------------------------------------- reading

@dataclass(frozen=True)
class Word:
    text: str
    box: Box


def _fit(size: tuple[int, int], max_side: int) -> tuple[int, int, float]:
    """The size to read a frame at (long side at most `max_side`) and the factor back to frame pixels.
    1080p reads as well as more (spike 9, 97 % of words) and much faster; 720p loses words."""
    w, h = size
    k = min(1.0, max_side / max(w, h))
    return round(w * k), round(h * k), (1.0 / k if k < 1.0 else 1.0)


def read_lines(image, langs: tuple[str, ...] = OCR_LANGS, max_side: int = 1920) -> list[Line]:
    """Lines of a PIL image by Windows OCR in every installed language, merged word by word (Windows only)."""
    import winocr  # Windows only; imported here so the rest of the module works anywhere

    w, h, back = _fit(image.size, max_side)
    if back != 1.0:
        image = image.resize((w, h))
    per_lang = []
    for lang in langs:
        try:
            result = winocr.recognize_pil_sync(image, lang)
        except Exception:  # noqa: BLE001 — a language pack that is not installed
            continue
        per_lang.append([Word(w["text"], Box(*(round(w["bounding_rect"][k] * back)
                                              for k in ("x", "y", "width", "height"))))
                         for ln in result.get("lines", []) for w in ln["words"] if w["text"].strip()])
    return merge_languages(per_lang)


def _script(ch: str) -> str:
    if "Ѐ" <= ch <= "ӿ":
        return "cyrillic"
    if ch.isascii() or "À" <= ch <= "ɏ":
        return "latin"
    return "other"


def _word_script(token: str) -> str | None:
    letters = [c for c in token if c.isalpha()]
    return _script(letters[0]) if letters else None


_NOT_RUSSIAN = set("іїјѕєґԁһӏҺ")  # Cyrillic letters ru OCR puts for Latin i, j, s, e, g, d, h, l


def _token_score(token: str) -> float:
    """How much a reading of one word looks like a real word of its own alphabet."""
    letters = [c for c in token if c.isalpha()]
    if not letters:
        return 0.0
    if len({_script(c) for c in letters}) > 1:
        return -2.0  # «1.2М», «аttасhмепt»: two alphabets in one word is a misreading
    core = token.strip(".,:;!?()[]{}\"'«»#@…")
    if re.search(r"[^\W\d_]\d+[^\W\d_]", core):
        return -1.0  # «Zeitabh5ngige»: a digit inside a word
    script = _script(letters[0])
    if script == "cyrillic" and any(c in _NOT_RUSSIAN for c in core.lower()):
        return -2.0  # «оигагіпд»: Latin read as Cyrillic
    if sum(c.isalpha() for c in core) < 2:
        return 0.0  # one letter (Russian «з» is frequent) says nothing about the reading
    word = core.lower().replace("ё", "е")
    langs = ("ru",) if script == "cyrillic" else tuple(l for l in LANGS if l != "ru")
    known = max(zipf_frequency(word, lang) for lang in langs)  # a word counts only in languages of its alphabet
    if script == "latin" and known < 2.0 and (re.search(r"[a-z][A-Z]", core) or "JI" in core or "bI" in core):
        return -2.0  # «neVITMH», «CTHaJIOB»: lowercase Cyrillic read as Latin capitals; «YouTube», «iPhone» are words
    return known


def _scores(texts: list[str]) -> list[float]:
    """Scores of the readings of one word; between a Latin and a Cyrillic reading, the Latin one loses a point for
    each capital the Cyrillic one does not have (lowercase т в н к м read as T B H K M)."""
    out = [_token_score(t) for t in texts]
    scripts = [_word_script(t) for t in texts]
    if "latin" in scripts and "cyrillic" in scripts:
        caps = min(sum(c.isupper() for c in t) for t, sc in zip(texts, scripts) if sc == "cyrillic")
        out = [s - min(2.0, max(0, sum(c.isupper() for c in t) - caps)) if sc == "latin" else s
               for t, s, sc in zip(texts, out, scripts)]
    return out


def _lines_of(words: list[Word]) -> list[list[int]]:
    """Indexes of words grouped into lines: one baseline, no wide gap."""
    order = sorted(range(len(words)), key=lambda i: words[i].box.y + words[i].box.h / 2)
    rows: list[list[int]] = []
    for i in order:
        b = words[i].box
        cy = b.y + b.h / 2
        row = next((r for r in rows if abs(cy - sum(words[j].box.y + words[j].box.h / 2 for j in r) / len(r))
                    <= 0.5 * max(b.h, max(words[j].box.h for j in r))), None)
        (row.append(i) if row is not None else rows.append([i]))
    lines = []
    for r in rows:
        r.sort(key=lambda i: words[i].box.x)
        cur = [r[0]]
        for i in r[1:]:
            prev = words[cur[-1]].box
            if words[i].box.x - (prev.x + prev.w) > 1.5 * max(prev.h, words[i].box.h):  # a word space is ~0.5 h
                lines.append(cur)
                cur = [i]
            else:
                cur.append(i)
        lines.append(cur)
    return lines


def merge_languages(per_lang: list[list[Word]]) -> list[Line]:
    """One reading per word, then lines anew from the chosen words. A word is read in every language; the
    reading that looks like a real word of its alphabet wins; where the readings are about even, the word takes
    the alphabet of its nearest sure neighbour in the line (a short «в», «no» or «Texe» cannot tell by itself)."""
    clusters: list[list[Word]] = []  # readings of one word, one per language
    for words in per_lang:
        taken: set[int] = set()
        for w in words:
            home = next((k for k, c in enumerate(clusters) if k not in taken and c[0].box.iou(w.box) >= 0.4), None)
            if home is None:
                clusters.append([w])
                taken.add(len(clusters) - 1)
            else:
                clusters[home].append(w)
                taken.add(home)
    if not clusters:
        return []
    texts = [[w.text for w in c] for c in clusters]
    scores = [_scores(t) for t in texts]
    best = [max(range(len(t)), key=lambda i, s=s: s[i]) for t, s in zip(texts, scores)]
    sure = [len(set(t)) == 1 or s[b] - max(x for i, x in enumerate(s) if i != b) >= 1.0
            for t, s, b in zip(texts, scores, best)]  # read the same in every language, or a clear winner
    anchors = [Word(t[b], c[0].box) for t, b, c in zip(texts, best, clusters)]
    out = []
    for line in _lines_of(anchors):
        chosen = []
        for pos, k in enumerate(line):
            pick = best[k]
            if not sure[k]:
                near = sorted((abs(q - pos), q) for q, kk in enumerate(line) if sure[kk] and _word_script(anchors[kk].text))
                if near:
                    want = _word_script(anchors[line[near[0][1]]].text)
                    same = [i for i, t in enumerate(texts[k]) if _word_script(t) == want]
                    plain = [i for i, t in enumerate(texts[k]) if _word_script(t) is None]
                    pick = (same or plain or [pick])[0]
            chosen.append(texts[k][pick])
        out.append(Line(" ".join(chosen), _union(anchors[k].box for k in line)))
    return sorted(out, key=lambda l: (l.box.y, l.box.x))


# ---------------------------------------------------------------- fallback items

_UI_PHRASES = re.compile("|".join(rf"(?:{p})" for p in (
    r"\bsuggested for you\b", r"\boriginal audio\b", r"\bliked by \S+ and (?:\d+ )?others\b", r"\bview all \d+ comments\b",
    r"\badd a comment\W*", r"\bsee translation\b", r"\bpaid partnership\b", r"\bfor you\s+following\b",
    r"\bshow (?:more|less)\b", r"\bsee more\b", r"\bview replies\b",
    r"\bmore from youtube\b", r"\byoutube (?:premium|music|kids|labs|studio)\b", r"\breport history\b",
    r"\bwatch later\b", r"\bliked videos\b", r"\byour (?:channel|videos|clips)\b",
    r"[\w.]+\s*[•·]\s*\d+\s*[smhdwy]\b",                              # «some_user • 6 d»
    r"[\d.,]+\s*[kmb]?\s*(?:views?|просмотр\w*|aufrufe|watching)\b",  # «1.2M views»
    r"\b(?:streamed\s+)?\d+\s*(?:seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?|wks?|months?|mos?|years?|yrs?|[smhdwy])\s+ago\b",
    r"@[\w.]+",                                                       # handles
)), re.I)
_UI_WORDS = frozenset("""like likes reply replies share subscribe subscribed follow following comment comments save
send more translate download downloads clip thanks remix sponsored messages reels
home shorts subscriptions explore create trending playlists playlist premium
notifications settings menu chats contacts calls stories feed""".split())
# not here, they are words of study titles too (docs/bugs.md #36): history, library, search, audio, join


def clean_line(text: str) -> str:
    """A line without the app's own words: tabs, «Suggested for you», «user • 6 d», views, ages, durations,
    handles, trailing counts; a line of nothing but buttons is empty."""
    t = _UI_PHRASES.sub(" ", " ".join(text.split()))
    tokens = [w for w in t.split() if w not in ("•", "·", "|")]
    num = lambda w: re.fullmatch(r"[\d.,]+[kmbKMB]?", w) is not None  # noqa: E731
    if len(tokens) >= 3 and num(tokens[-1]) and num(tokens[-2]):
        while tokens and num(tokens[-1]):
            tokens.pop()  # «… 0 067»: like and comment counts under a post («Channel 2» keeps its 2)
    if tokens and all(re.fullmatch(r"\d{1,2}(?::\d{2}){1,2}|[\d.,]+[kmbKMB]?", w) or not any(c.isalnum() for c in w)
                      for w in tokens):
        return ""  # a duration or a count alone («12:34», «15K»); «ratio 1:20» inside a line stays
    if any(w.lower().strip(".,:!") in _UI_WORDS for w in tokens) and \
            all(w.lower().strip(".,:!") in _UI_WORDS or not any(c.isalnum() for c in w) for w in tokens):
        return ""  # buttons only («+ Create», «Home»); «History 101» keeps its number
    return " ".join(tokens).strip(" •·|")


def is_ui_junk(text: str) -> bool:
    """The app's own words (Like, Reply, Subscribe, views, «3 days ago», durations): not a post's content."""
    return clean_line(text) == ""


def _n_words(text: str) -> int:
    return sum(1 for tok in text.split() if sum(c.isalpha() for c in tok) >= 2)


_DOMAIN = re.compile(r"[\w-]+\.(?:com|org|net|de|ru|io|tv|me|app|dev|edu|gov|co|uk|fr|it|es|nl|ch|at|pl|ua|be|"
                     r"info|biz|ly|gg|so|ai|eu|us|ca|jp|cn|kr|in|br|su|by|kz)(?:\b|/)", re.I)
_ADDRESS = re.compile(r"^(?:https?://)?(?:www\.)?[\w-]+(?:\.[\w-]+)*\.[a-z]{2,6}(?:[/:?#]\S*)?$", re.I)


def _without_browser_bars(lines: list[Line], height: int) -> list[Line]:
    """A pasted full-screen shot shows the browser's own bars: tabs, the address line, bookmarks. The live loop
    never sees them (the frame is the page's content only); here, an address line near the top («www.youtube.com»)
    marks them: everything above it goes, and so does a row of three or more labels right under it (bookmarks)."""
    def is_address(text: str) -> bool:
        # «@ www.youtube.com», «е v mwv.youtube.com/watch?v =AbC»: icons come back as signs or letters, «www» as «mwv»
        tokens = text.split()
        return 0 < len(tokens) <= 6 and any(_DOMAIN.search(t) for t in tokens)
    top = [l for l in lines if l.box.y + l.box.h <= 0.2 * height and is_address(l.text)]
    if not top:
        return lines
    addr = max(top, key=lambda l: l.box.y)
    cut = addr.box.y + addr.box.h
    under = [l for l in lines if 0 <= l.box.y - cut <= 2.5 * addr.box.h]
    if len(under) >= 3:
        cut = max(l.box.y + l.box.h for l in under)
    return [l for l in lines if l.box.y + l.box.h / 2 > cut]


_GUIDE = frozenset("""home shorts subscriptions you history playlists library explore trending music gaming news sports
learning live podcasts downloads settings""".split()) | frozenset({
    "watch later", "liked videos", "your videos", "your channel", "show more", "show less", "more from youtube",
    "movies & tv", "fashion & beauty", "report history", "send feedback", "главная", "подписки", "вы", "история",
    "понравившиеся", "смотреть позже", "навигатор", "музыка"})


def _without_guide_column(lines: list[Line], width: int) -> list[Line]:
    """A site's own left column (YouTube's guide: Home, Shorts, Subscriptions, History, Explore…): three or more of
    its named entries stacked near the left edge give the column's right edge, and everything left of it goes -
    subscriptions, menu items and the link a hover shows in the status bar (owner's decision: anchors by name,
    position relative to what was found, no pixels)."""
    def name(t: str) -> str:
        return " ".join(re.sub(r"[>•·]", " ", t).split()).casefold()
    anchors = [l for l in lines if name(l.text) in _GUIDE and l.box.x + l.box.w / 2 < 0.25 * width]
    if len(anchors) < 3:
        return lines
    left = min(l.box.x for l in anchors)
    column = [l for l in anchors if l.box.x - left <= 3 * max(l.box.h, 12)]
    if len(column) < 3:
        return lines
    edge = max(l.box.x + l.box.w for l in column) + 2 * max(l.box.h for l in column)
    return [l for l in lines if l.box.x + l.box.w / 2 > edge]


def _without_chip_rows(lines: list[Line]) -> list[Line]:
    """A row of three or more labels of one or two words, close together on one baseline, is a bar of filter
    chips or tabs, not a post; it is taken out before blocks are built, or a sticky chip bar glues to the titles
    under it. Card titles and channel names stand far apart (a thumbnail's width), chips nearly touch."""
    short = sorted((l for l in lines if _n_words(l.text) <= 2), key=lambda l: l.box.x)
    drop: set[int] = set()
    for l in short:
        cy = l.box.y + l.box.h / 2
        row = [m for m in short if abs(m.box.y + m.box.h / 2 - cy) <= 0.5 * max(l.box.h, m.box.h)]
        run = [row[0]] if row else []
        for m in row[1:]:
            prev = run[-1].box
            if m.box.x - (prev.x + prev.w) <= 4 * max(prev.h, m.box.h):
                run.append(m)
            else:
                if len(run) >= 3:
                    drop.update(id(x) for x in run)
                run = [m]
        if len(run) >= 3:
            drop.update(id(x) for x in run)
    return [l for l in lines if id(l) not in drop]


def blocks(lines: list[Line], width: int, height: int) -> list[ScreenItem]:
    """Lines into blocks by vertical gaps (up to 2.5 line heights: a card's title, channel and meta lines) and
    columns, as they stand on the screen; then page furniture is dropped and the apps' own words are cleaned
    out (clean_line). Rows of cards are apart by a thumbnail.

    Not a post: three lines and more, nearly all of one or two words - a menu («Home», «Shorts», «Watch later»…);
    a block whose content is one line under four words - a button or a filter chip («Espresso Machine»).
    A card has a title and a channel line; a short has a title of a few words."""
    raw = _without_chip_rows(_without_guide_column(_without_browser_bars(
        sorted((l for l in lines if any(c.isalpha() for c in l.text)), key=lambda l: (l.box.y, l.box.x)), height), width))
    groups: list[list[Line]] = []
    for line in raw:
        home = None
        for g in groups:
            last = g[-1].box
            gap = line.box.y - (last.y + last.h)
            overlap = min(line.box.x + line.box.w, last.x + last.w) - max(line.box.x, last.x)
            if -last.h <= gap <= 2.5 * max(last.h, line.box.h) and overlap >= 0.3 * min(line.box.w, last.w):
                home = g
        if home is None:
            groups.append([line])
        else:
            home.append(line)
    items = []
    for g in groups:
        if len(g) >= 3 and sum(_n_words(l.text) <= 2 and l.text.lstrip("•·+> ")[:1].isupper() for l in g) >= 0.8 * len(g):
            continue  # a menu: nearly every line one or two words, each its own item with a capital; a big caption of a
            # short is a sentence broken into lines - «transform and», «theorem» (docs/bugs.md #35)
        content = [Line(c, l.box) for l in g if (c := clean_line(l.text)) and any(ch.isalpha() for ch in c)]
        n = sum(_n_words(l.text) for l in content)
        if not content or n < (4 if len(content) == 1 else 3):
            continue  # a button, a chip, a channel name alone
        items.append(ScreenItem(text_seen=" ".join(l.text for l in content), box=_union(l.box for l in content)))
    return items


# ---------------------------------------------------------------- exact boxes

def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.casefold()).split())


def refine_boxes(items: list[ScreenItem], lines: list[Line], margin: float = 0.25) -> list[ScreenItem]:
    """An item's VLM box becomes the union of the OCR lines of its text near it; no such lines - box as it was.
    Lines of fewer than three letters (an avatar's «A», corner noise) never count; punctuation does not matter
    («…Convolution.» is the same line) (docs/bugs.md #37)."""
    out = []
    for item in items:
        text = f" {_norm(f'{item.topic} {item.text_seen}')} "
        near = []
        for l in lines:
            words = _norm(l.text)
            if sum(c.isalpha() for c in words) < 3 or f" {words} " not in text:
                continue
            if item.box is not None:
                b = item.box
                cx, cy = l.box.x + l.box.w / 2, l.box.y + l.box.h / 2
                if not (b.x - margin * b.w <= cx <= b.x + (1 + margin) * b.w and
                        b.y - margin * b.h <= cy <= b.y + (1 + margin) * b.h):
                    continue
            near.append(l.box)
        out.append(replace(item, box=_union(near)) if near else item)
    return out
