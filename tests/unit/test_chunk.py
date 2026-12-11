from most.library.chunk import chunk_section, est_tokens

WORDS = [f"w{i}" for i in range(1000)]


def pages_of(words, per_page=250):
    return [(p + 1, " ".join(words[i:i + per_page])) for p, i in enumerate(range(0, len(words), per_page))]


def test_every_word_lands_in_some_chunk():
    chunks = chunk_section(pages_of(WORDS))
    seen = set(" ".join(c.text for c in chunks).split())
    assert set(WORDS) <= seen


def test_chunk_sizes_in_range_except_last():
    chunks = chunk_section(pages_of(WORDS))
    assert len(chunks) > 1
    for c in chunks[:-1]:
        assert 100 <= c.tokens <= 450


def test_neighbour_chunks_overlap():
    chunks = chunk_section(pages_of(WORDS))
    for a, b in zip(chunks, chunks[1:]):
        assert set(a.text.split()) & set(b.text.split())


def test_chunk_page_is_page_of_its_first_word():
    chunks = chunk_section(pages_of(WORDS, per_page=250))
    for c in chunks:
        first = int(c.text.split()[0][1:])
        assert c.page == first // 250 + 1


def test_empty_pages_give_no_chunks():
    assert chunk_section([(1, "   "), (2, "")]) == []


def test_short_section_gives_one_chunk():
    chunks = chunk_section([(4, "RSA uses two primes.")])
    assert len(chunks) == 1 and chunks[0].page == 4 and chunks[0].text == "RSA uses two primes."


def test_hyphenated_line_break_is_joined():
    chunks = chunk_section([(1, "public-key crypto-\ngraphy is fun")])
    assert "cryptography" in chunks[0].text


def test_token_estimate_is_words_times_1_3():
    assert est_tokens("a b c d e f g h i j") == 13


def test_image_credits_are_not_text():
    # A caption credit repeated under every figure of a textbook (in 430 of 1338 chunks of one book).
    page = ("Figure 1.2 Computer science is everywhere.\n(attribution: Copyright Rice University, OpenStax,\n"
            "under CC BY NC-SA 4.0 license) The memory hierarchy (credit: modification of \"Arpanet 1974\" by "
            "Yngvar/Wikipedia, Public Domain) keeps data close. Abbildung 3 (Quelle: Tanenbaum, 2014) zeigt den "
            "Kern (Kernel). Рисунок (источник: Википедия) и текст. Two photos (credit a: NASA; credit b: modification of work from Psychology 2e) side by side.")
    text = chunk_section([(1, page)])[0].text
    assert text == ("Figure 1.2 Computer science is everywhere. The memory hierarchy keeps data close. "
                    "Abbildung 3 zeigt den Kern (Kernel). Рисунок и текст. Two photos side by side.")
