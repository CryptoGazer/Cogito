"""Text normalization for words and terms (bugs.md 16-19, the review's unicode findings)."""
import unicodedata

from most.engine.retrieve import content_words
from most.library.terms import Dictionary, title_terms
from most.words import fold_map, words

NFD = lambda s: unicodedata.normalize("NFD", s)  # noqa: E731  (how macOS and pdflatex often write umlauts)


def test_words_of_decomposed_umlauts_stay_whole():
    assert words(NFD("Zeitabhängige Schrödingergleichung")) == ["zeitabhängige", "schrödingergleichung"]
    assert words(NFD("Линейная свёртка")) == ["линейная", "свёртка"]


def test_ligatures_become_letters():
    assert words("Diﬀerentialgleichungen und Oberﬂächenintegrale") == [
        "differentialgleichungen", "und", "oberflächenintegrale"]
    assert "differentialgleichungen" in title_terms("Diﬀerentialgleichungen")


def test_english_contractions_are_function_words_with_either_apostrophe():
    assert content_words("i'm sure don't let's it's that's fine") == ["sure", "fine"]
    assert content_words("I’m sure it’s fine") == ["sure", "fine"]


def test_fold_map_points_every_folded_char_back_into_the_original():
    text = NFD("Gaußsche Diﬀerenz")
    folded, pos = fold_map(text)
    assert folded == "gausssche difference"[:len(folded)] or folded.startswith("gausssche diff")
    assert len(pos) == len(folded) + 1 and pos[0] == 0 and pos[-1] == len(text)
    assert all(a <= b for a, b in zip(pos, pos[1:]))


def _found(d: Dictionary, text: str) -> list[tuple[str, str]]:
    """(term, the text the hit covers in the original string)."""
    return [(h.term, text[h.start:h.end]) for h in d.find(text)]


def test_dictionary_finds_a_term_written_with_a_curly_apostrophe():
    d = Dictionary.build([("parseval's theorem", 1), ("theorem", 2)], 5)
    assert _found(d, "Parseval’s theorem rocks") == [("parseval's theorem", "Parseval’s theorem")]


def test_dictionary_finds_terms_in_decomposed_text_with_offsets_into_it():
    d = Dictionary.build([("zeitabhängige felder", 1)], 5)
    text = NFD("Über zeitabhängige Felder")
    assert _found(d, text) == [("zeitabhängige felder", NFD("zeitabhängige Felder"))]


def test_dictionary_matches_across_ligatures_sharp_s_and_yo():
    d = Dictionary.build([("diﬀerentialgleichungen", 1), ("gaußsche integralsatz", 2), ("свёртка", 3)], 5)
    assert [t for t, _ in _found(d, "Differentialgleichungen heute")] == ["differentialgleichungen"]
    assert _found(d, "DER GAUSSSCHE INTEGRALSATZ") == [("gaußsche integralsatz", "GAUSSSCHE INTEGRALSATZ")]
    assert _found(d, "линейная свертка") == [("свёртка", "свертка")]
