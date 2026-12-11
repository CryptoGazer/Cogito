"""Words in any alphabet, for the engine and the library (owner, 2026-12-10: materials may be English, German or
Russian — the owner's own script is German).

A word is letters of any alphabet, with ' ’ or - inside (umlauts, ß and Cyrillic included); digits are not words.
Before 2026-12-10 words were [A-Za-z] only: «Zeitabhängige» became «zeitabh» + «ngige» and Russian gave no words.

Text is brought to one form first (NFKC): an umlaut written as a letter plus a combining mark (macOS, pdflatex)
is one letter again, and the ligatures ﬀ ﬁ ﬂ ﬃ ﬄ of pdflatex become letters (docs/bugs.md #17-18). Matching terms
goes further (`fold_map`): case folded (ß = ss), ё = е, ’ = ', with every character mapped back into the original
text, so a hit is highlighted where it stands.
"""
from __future__ import annotations

import re
import unicodedata

_L = r"[^\W\d_]"                     # one letter, any alphabet
WORD = re.compile(rf"{_L}(?:{_L}|['’-])*{_L}|{_L}")

# Languages whose word frequencies decide how everyday a word is (wordfreq has all three).
LANGS = ("en", "de", "ru")

# Function words of posts. German words that are also English words (die, war, hat, bin, man, so, also, will, an,
# in, was, da, um) are left out on purpose: dropping them would eat English content words.
STOP_EN = frozenset("""
a about after again all also am an and any are as at be been being but by can could did do does doing
don dont for from get got had has have having he her here hers him his how i if im in into is it its
just let lets like me more most much my no nor not now of off on once only or other our out over own
really same she should so some such than that thats the their them then there these they this those
through to too under until up us very was we were what when where which while who whom why will with
would you your yours yeah lol omg pov tbh
i'm i've i'll i'd you're you've you'll you'd he's she's it's we're we've we'll they're they've they'll
that's there's here's what's who's let's don't doesn't didn't isn't aren't wasn't weren't can't couldn't
won't wouldn't shouldn't haven't hasn't hadn't ain't
""".split())
STOP_DE = frozenset("""
der das den dem des ein eine einer eines einem einen und oder aber nicht ist sind waren sein seine ihre
ich du er sie es wir ihr mich dich sich mir dir uns euch mein dein zu zum zur im ins am auf aus bei mit nach
von vor für über unter durch gegen ohne bis als wie wenn dass daß weil auch noch schon nur sehr doch nein
hier dort wer wo warum dann denn habe haben hast wird werden wurde wurden kann können muss müssen soll
sollen diese dieser dieses jetzt immer wieder etwas nichts alle allem allen aller alles mehr viel viele
kein keine keinen
""".split())
STOP_RU = frozenset("""
и в во не что он на я с со как а то все всё она так его но да ты к у же вы за бы по только ее её мне было
вот от меня еще ещё нет о из ему теперь когда даже ну ли если уже или ни быть был него до вас опять уж вам
ведь там потом себя ничего ей может они тут где есть надо ней для мы тебя их чем была сам без будто чего
раз тоже себе под будет ж тогда кто этот того потому этого какой ним здесь этом один почти мой тем чтобы
нее неё сейчас были куда зачем всех можно при об хоть после над больше тот через эти нас про всего них
какая много это эта эту этой свою перед лучше чуть том такой им более всегда конечно между
""".split())
STOP = STOP_EN | STOP_DE | STOP_RU

# Words that never start or end a section title's term: function words and «chapter» words, in the three languages.
TITLE_STOP = frozenset("""
a an and are as at be by for from in into is it its of on or that the this to with via
introduction chapter section part appendix exercises problems summary notes review
der die das den dem des ein eine einer und oder von zu zum zur im mit für über als bei auf aus durch nach vor
unter ohne einleitung kapitel abschnitt teil anhang übung übungen aufgabe aufgaben zusammenfassung lösungen
и в во на с со по для о об из к от до как или а но не введение глава раздел часть приложение упражнения
задача задачи итоги заключение
""".split())


def normal(text: str) -> str:
    """One form for the same letters: NFKC (composed umlauts, ligatures as letters), ’ written as '."""
    return unicodedata.normalize("NFKC", text).replace("’", "'")


def words(text: str) -> list[str]:
    """The words of `text` in one form, lower case, ’ written as '."""
    return [w.lower() for w in WORD.findall(normal(text))]


def _fold(piece: str) -> str:
    return unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", piece).casefold()) \
        .replace("ё", "е").replace("’", "'")


def fold_map(text: str) -> tuple[str, list[int]]:
    """`text` folded for matching, and for every folded character the index in `text` it comes from
    (plus len(text) at the end), never decreasing. A letter with its combining marks folds as one piece."""
    if text.isascii():  # most posts: lower case is the whole fold, one character for one
        return text.lower(), list(range(len(text) + 1))
    out: list[str] = []
    pos: list[int] = []
    i, n = 0, len(text)
    while i < n:
        j = i + 1
        while j < n and unicodedata.combining(text[j]):
            j += 1
        f = _fold(text[i:j])
        out.append(f)
        pos.extend([i] * len(f))
        i = j
    pos.append(n)
    return "".join(out), pos
