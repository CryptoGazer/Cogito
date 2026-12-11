from most.eval.markup_quality import key_term_found, score_section

GOLDEN = {"title": "Eigenvalues and Eigenvectors", "prerequisites": ["Determinants"],
          "key_terms": ["eigenvalue", "eigenvector", "null space", "characteristic equation", "determinant"]}


def test_a_key_term_is_found_inside_a_longer_term_or_as_a_shorter_one_keeping_its_head_word():
    assert key_term_found("eigenvalue", ["Eigenvalues and Eigenvectors"])  # plural, inside a phrase
    assert key_term_found("residual", ["residual vector"])
    assert key_term_found("ad minus bc", ["ad - bc"])                     # same words without "minus"
    assert not key_term_found("singular matrix", ["singular"])            # head word "matrix" missing
    assert not key_term_found("dot product", ["v dot u"])


def test_score_counts_key_terms_before_and_after_the_filter_and_checks_prerequisites():
    markup = {"terms": ["eigenvalue", "null space", "lambda"], "dropped_terms": ["P", "eigenvector u"],
              "prereq_titles": ["Determinants"]}
    s = score_section(markup, GOLDEN)
    assert (s["key_found_raw"], s["key_found"], s["key_total"]) == (3, 2, 5)
    assert s["dropped"] == 2 and s["raw_terms"] == 5
    assert s["prereq_ok"] is True
    assert score_section({**markup, "prereq_titles": []}, GOLDEN)["prereq_ok"] is False
