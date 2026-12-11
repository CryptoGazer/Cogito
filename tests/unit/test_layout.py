"""Where a section's text lies in its PDF: from its own heading to the next section's heading, not from page
to page (docs/3-architecture.md, section 3, steps 2–3). In a textbook most sections begin mid-page."""
import pymupdf
import pytest

from most.library.layout import lines_within, page_texts, read_layout, section_at, section_bounds
from tests.unit import pdf_factory as pf

SHARED = [("2.1 Hash Tables", 1), ("2.2 Balanced Search Trees and Their Rotations", 2), ("2.3 Graph Traversal", 3),
          ("2.4 Topological Sorting", 3), ("2.5 Shortest Paths", 4)]


@pytest.fixture
def shared(tmp_path):
    with pymupdf.open(pf.with_shared_pages(tmp_path / "trees.pdf")) as doc:
        layout = read_layout(doc)
    bounds = section_bounds(layout, SHARED)
    texts = [" ".join(ln.text for ln in lines) for lines in lines_within(layout, bounds)]
    return layout, bounds, dict(zip((t for t, _ in SHARED), texts))


def test_a_section_starts_at_its_heading_not_at_the_top_of_the_page(shared):
    _, bounds, text = shared
    assert bounds[1].found and bounds[1].start[0] == 2 and bounds[1].start[1] > 150
    assert "Collisions end the story of hashing" in text["2.1 Hash Tables"]
    assert "Collisions" not in text["2.2 Balanced Search Trees and Their Rotations"]


def test_the_lines_above_a_heading_stay_with_the_previous_section(shared):
    _, _, text = shared
    assert "Rotations finish the topic" in text["2.2 Balanced Search Trees and Their Rotations"]
    assert "Rotations finish" not in text["2.3 Graph Traversal"]
    assert text["2.3 Graph Traversal"].startswith("2.3 Graph Traversal")


def test_a_heading_wrapped_over_two_lines_is_found(shared):
    _, bounds, text = shared
    assert bounds[1].found
    assert text["2.2 Balanced Search Trees and Their Rotations"].startswith("2.2 Balanced Search Trees")


def test_a_running_header_with_the_title_in_small_type_does_not_move_the_start(shared):
    _, bounds, _ = shared
    assert bounds[2].found and bounds[2].start == (3, pytest.approx(300, abs=1))


def test_a_section_whose_title_is_not_printed_shares_the_page_and_loses_nothing(shared):
    _, bounds, text = shared
    assert not bounds[3].found
    assert "Depth-first search" in text["2.3 Graph Traversal"]          # 2.3 keeps the rest of its page
    assert "Depth-first search" in text["2.4 Topological Sorting"]      # 2.4 may begin anywhere below 2.3
    assert "Topological order" in text["2.4 Topological Sorting"]
    assert "Topological order" not in text["2.3 Graph Traversal"]
    assert "Breadth-first" not in text["2.2 Balanced Search Trees and Their Rotations"]


def test_every_line_of_the_book_belongs_to_some_section(shared):
    layout, bounds, _ = shared
    owned = {id(ln) for lines in lines_within(layout, bounds) for ln in lines}
    assert all(id(ln) in owned for ln in layout.lines)


def test_page_texts_keep_reading_order_and_pages(shared):
    layout, bounds, _ = shared
    pages = page_texts(lines_within(layout, bounds)[0])
    assert [p for p, _ in pages] == [1, 2]
    assert pages[1][1].splitlines()[0].startswith("Collisions end")


def test_a_point_on_the_page_belongs_to_the_section_whose_text_is_there(shared):
    _, bounds, _ = shared
    assert section_at(bounds, 2, 80) == 0        # tail of 2.1 above the 2.2 heading
    assert section_at(bounds, 2, 300) == 1
    assert section_at(bounds, 4, 80) == 3        # the unprinted 2.4 owns the top of page 4
    assert section_at(bounds, 4, None) == 4      # no position: the last section starting on or before the page


def test_line_text_keeps_a_space_set_as_a_run_of_its_own(tmp_path):
    with pymupdf.open(pf.with_code_spans(tmp_path / "code.pdf")) as doc:
        layout = read_layout(doc)
        plain = doc[0].get_text().split()
    words = " ".join(ln.text for ln in layout.lines).split()
    assert "return" in words and "0;" in words and "return0;" not in words
    assert words == plain


def test_without_headings_each_section_starts_at_the_top_of_its_page(tmp_path):
    with pymupdf.open(pf.with_toc(tmp_path / "a.pdf")) as doc:
        layout = read_layout(doc)
    bounds = section_bounds(layout, [("Intro", 1), ("RSA", 3), ("Diffie-Hellman", 6)])
    assert [b.start for b in bounds] == [(1, 0.0), (3, 0.0), (6, 0.0)]
    assert [b.found for b in bounds] == [False, False, False]


def test_notes_in_the_right_margin_are_not_part_of_the_text(tmp_path):
    with pymupdf.open(pf.nested_script(tmp_path / "s.pdf")) as doc:
        layout = read_layout(doc)
    page2 = " ".join(line.text for line in layout.lines if line.page == 2)
    assert "Rechensystem" in page2 and "Kirill" not in page2 and "Link auf Treiber" not in page2
    assert any("Kirill Link auf Treiber" in line.text for line in layout.lines if line.page == 4)  # in the column


def test_running_headers_and_footers_are_not_part_of_the_text(tmp_path):
    with pymupdf.open(pf.slide_deck(tmp_path / "d.pdf")) as doc:
        layout = read_layout(doc)
    texts = [(line.page, line.text) for line in layout.lines]
    assert not [t for _p, t in texts if "Vorlesung IT-Sicherheit" in t]                       # footer of every slide
    assert {p for p, t in texts if "Technische Universität München" in t} == {1}              # the cover's own line stays
    assert any(t == "Wie entsteht ein Zertifikat?" for _p, t in texts)                        # a title near the top stays


def test_a_running_header_whose_words_change_with_the_chapter_is_not_text(tmp_path):
    with pymupdf.open(pf.with_chapter_headers(tmp_path / "b.pdf")) as doc:
        layout = read_layout(doc)
    texts = [(line.page, line.text) for line in layout.lines]
    assert not [t for _p, t in texts
                if any(name in t for name in ("Hash Tables", "Search Trees", "Graph Traversal"))]  # every header
    assert {p for p, t in texts if t.startswith("Body text") and t.endswith("line 0.")} == set(range(1, 13))
    assert {p for p, t in texts if "A footnote" in t} == {3, 7}                      # footnotes stay
