import pytest

from most.library.terms import Dictionary, term_weight, title_terms


def test_title_terms_are_ngrams_without_stopwords_and_numbers():
    terms = title_terms("3.2 The RSA Cryptosystem")
    assert "rsa" in terms and "cryptosystem" in terms and "rsa cryptosystem" in terms
    assert "the" not in terms and "3.2" not in terms
    assert not any(t.startswith("the ") for t in terms)


def test_title_terms_max_three_words():
    assert all(len(t.split()) <= 3 for t in title_terms("Fast Fourier Transform Algorithm Details"))


def test_common_term_in_many_sections_is_weak():
    assert term_weight("cosine", df=12, n_sections=40) < 0.35


def test_rare_term_in_one_section_is_strong():
    assert term_weight("parseval's theorem", df=1, n_sections=40) > 0.7


def test_everyday_word_is_weak_even_if_unique():
    assert term_weight("function", df=1, n_sections=40) < 0.4


def test_weight_in_unit_interval():
    for t, df in [("rsa", 1), ("the", 40), ("zzqx", 1)]:
        assert 0.0 <= term_weight(t, df=df, n_sections=40) <= 1.0


def test_single_section_library_does_not_divide_by_zero():
    assert 0.0 <= term_weight("rsa", df=1, n_sections=1) <= 1.0


@pytest.fixture
def d():
    return Dictionary.build([("sin", 1), ("rsa", 2), ("public key", 2), ("public key cryptography", 3),
                             ("cosine", 4), ("cosine", 5)], n_sections=40)


def test_no_match_inside_a_word(d):
    assert d.find("a single sinner") == []


def test_case_insensitive(d):
    hits = d.find("Breaking RSA is hard")
    assert [(h.term, h.section_id) for h in hits] == [("rsa", 2)]
    assert (hits[0].start, hits[0].end) == (9, 12)


def test_longest_overlapping_match_wins(d):
    hits = d.find("intro to public key cryptography today")
    assert {h.term for h in hits} == {"public key cryptography"}


def test_term_in_two_sections_gives_two_hits_with_same_weight(d):
    hits = d.find("cosine everywhere")
    assert sorted(h.section_id for h in hits) == [4, 5]
    assert hits[0].weight == hits[1].weight


def test_weights_follow_document_frequency(d):
    rsa = d.find("rsa")[0].weight
    cos = d.find("cosine")[0].weight
    assert rsa > cos


def test_latex_emoji_and_empty_do_not_crash(d):
    assert d.find("") == []
    d.find("$\sum_{n} a_n \cos(n\omega t)$ 🔥🔥 İstanbul")


def test_empty_dictionary_finds_nothing():
    assert Dictionary.build([], n_sections=0).find("rsa") == []


# Materials may be German or Russian (the owner's own script is German): words are letters of any alphabet.

def test_title_terms_keep_umlauts_and_skip_german_function_words():
    terms = title_terms("5 Zeitabhängige elektrodynamische Felder und Wellen")
    assert "zeitabhängige" in terms and "elektrodynamische felder" in terms
    assert "zeitabh" not in terms and "ngige" not in terms
    assert "und" not in terms and "felder und" not in terms


def test_title_terms_in_russian_skip_chapter_words():
    assert title_terms("Глава 3. Уравнения Максвелла") == ["уравнения", "максвелла", "уравнения максвелла"]


def test_rarity_counts_everyday_german_and_russian_words_as_common():
    assert term_weight("haus", 1, 10) < 0.3      # everyday German, rare in English
    assert term_weight("дом", 1, 10) < 0.3       # everyday Russian
    assert term_weight("eigenwert", 1, 10) > 0.9  # a real term


def test_a_weight_set_by_hand_is_kept_and_the_rest_follow_specificity():
    d = Dictionary.build([("velocimetry", 1, 0.0), ("velocimetry", 2), ("fourier", 1, None)], n_sections=10)
    weights = dict(d.entries["velocimetry"])
    assert weights[1] == 0.0 and weights[2] > 0  # section 2 keeps the computed weight
    assert dict(d.entries["fourier"])[1] == Dictionary.build([("fourier", 1)], 10).entries["fourier"][0][1]
