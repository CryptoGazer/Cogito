"""Model terms are matched as whole words in posts: letters, letter soup and everyday words would hook anything."""
import json

import pytest

from most.library.markup import SectionContext, clean_terms, markup_section

# Terms Qwen3.8-27B gave for the golden linear algebra sections (P1, 2026-12-10).
P1_TERMS = ["two-by-two matrix", "entries a, b, c, d", "row order", "determinant", "ad - bc", "square matrix",
            "singular", "determinant is zero", "two products", "subtract", "A = P D P^-1", "P", "D",
            "v dot u", "u * ((v dot u) / (u dot u))", "line spanned by u", "columns of P", "det(A - lambda I) = 0"]


@pytest.mark.parametrize("term", ["P", "D", "u", "v", "ad - bc", "A = P D P^-1", "entries a, b, c, d", "v dot u",
                                  "u * ((v dot u) / (u dot u))", "x_1, x_2"])
def test_letters_letter_soup_and_bare_formulas_are_dropped(term):
    assert clean_terms([term]) == ((), (term,))


@pytest.mark.parametrize("term", ["key", "data", "system", "time", "network", "model", "Public"])
def test_single_everyday_words_are_dropped(term):
    assert clean_terms([term])[0] == ()


@pytest.mark.parametrize("term", ["determinant", "subtract", "eigenvalue", "public key", "time series", "file system",
                                  "two-by-two matrix", "columns of P", "line spanned by u", "det(A - lambda I) = 0",
                                  "matrix P", "QR", "LU decomposition", "RSA", "Eigenwert", "собственный вектор",
                                  "время выполнения", "lambda"])
def test_specific_terms_phrases_acronyms_and_other_alphabets_stay(term):
    assert clean_terms([term]) == ((term,), ())


# Seen in the markup of a German lecture and script (2026-12-10): counts, dates, certificate fields,
# code, lists and whole sentences. None of them is a term a post would name.
@pytest.mark.parametrize("term", ["12 forged certificates", "200.000 Nutzer", "4 Bytes",
                                  "3 ns bis 9 s", "Not Before: Mar 2 10:00:00 2025 GMT",
                                  "Basic Constraints: CA:FALSE", "Extended Key Usage: Server Authentication",
                                  "xor eax, eax", "kill(pid, signal)", "development, operation, and maintenance",
                                  "Der Kern bleibt so klein wie nur möglich"])
def test_counts_dates_fields_code_lists_and_sentences_are_dropped(term):
    assert clean_terms([term]) == ((), (term,))


@pytest.mark.parametrize("term", ["RFC 8555", "4G cellular", "32-bit Zähler", "1:1-Abbildung", "CA:TRUE", "HFS+",
                                  "free and open source software (FOSS)", "Windows NT 4.0"])
def test_numbered_names_and_six_word_phrases_stay(term):
    assert clean_terms([term]) == ((term,), ())


def test_order_is_kept_and_case_duplicates_collapse():
    kept, dropped = clean_terms(["Eigenvalue", "P", "eigenvalue", "null space", "key"])
    assert kept == ("Eigenvalue", "null space")
    assert dropped == ("P", "eigenvalue", "key")


def test_p1_terms_of_qwen_27b():
    kept, dropped = clean_terms(P1_TERMS)
    assert set(dropped) == {"entries a, b, c, d", "ad - bc", "A = P D P^-1", "P", "D", "v dot u",
                            "u * ((v dot u) / (u dot u))"}
    assert len(kept) + len(dropped) == len(P1_TERMS)


class Setup:
    def __init__(self, terms):
        self.terms = terms

    def chat(self, role, messages, *, temperature):
        return json.dumps({"summary": "Determinants of two-by-two matrices.", "terms": self.terms,
                           "topics": ["Determinants"], "skills": [], "prereq_titles": []})


def test_markup_section_returns_clean_terms_and_shows_what_it_dropped():
    raw = ["determinant", "P", "D", "square matrix", "key", "singular matrix"]
    markup = markup_section(Setup(raw), SectionContext("Determinants", "For a two-by-two matrix ..."))
    assert markup.terms == ("determinant", "square matrix", "singular matrix")
    assert markup.dropped_terms == ("P", "D", "key")


def test_markup_section_accepts_a_reply_whose_terms_all_drop():
    """Validation counts the model's terms; the filter after it may leave none — title terms still exist."""
    markup = markup_section(Setup(["P", "D", "u", "v", "key"]), SectionContext("Vectors", "u and v ..."))
    assert markup.terms == () and len(markup.dropped_terms) == 5


def test_a_skill_written_as_a_plain_string_is_accepted():
    """Without thinking Qwen writes skills as strings, not {"name": ...}; the meaning is the same (P2)."""
    from most.library.markup import MarkupError, SkillMarkup, parse_markup_json
    raw = {"summary": "Projection of v onto u.", "terms": ["orthogonal projection", "dot product", "residual vector",
                                                           "unit vector", "orthogonality"],
           "topics": ["Projection"], "skills": ["Project a vector onto a line", {"name": "Check orthogonality"}],
           "prereq_titles": []}
    m = parse_markup_json(json.dumps(raw))
    assert m.skills == (SkillMarkup("Project a vector onto a line"), SkillMarkup("Check orthogonality"))
    with pytest.raises(MarkupError):
        parse_markup_json(json.dumps({**raw, "skills": ["  "]}))
    with pytest.raises(MarkupError):
        parse_markup_json(json.dumps({**raw, "skills": [42]}))


def test_a_field_the_model_adds_is_ignored_not_a_failure():
    # gpt-oss-20b echoed the prompt's metadata (2026-12-11): every section failed with «unexpected fields»
    from most.library.markup import parse_markup_json
    markup = parse_markup_json(json.dumps({"summary": "Keys.", "terms": ["key pair", "modulus", "prime", "cipher", "exponent"],
                                           "topics": [], "skills": [], "prereq_titles": [], "language": "German",
                                           "section_path": "Kapitel 1"}))
    assert markup.summary == "Keys." and len(markup.terms) == 5
