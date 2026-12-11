import pymupdf
import pytest

from most.library.pdf import NO_TEXT_LAYER, check_text_layer, document_title, extract_sections, is_service_title
from tests.unit import pdf_factory as pf


def sections_of(path):
    with pymupdf.open(path) as doc:
        return extract_sections(doc), doc.page_count


def assert_covers_without_gaps(secs, n_pages):
    pages = sorted((s.page_from, s.page_to) for s in secs)
    assert pages[0][0] == 1
    assert pages[-1][1] == n_pages
    for (a0, a1), (b0, b1) in zip(pages, pages[1:]):
        assert b0 in (a1, a1 + 1), f"gap or overlap between {a0}-{a1} and {b0}-{b1}"
    assert all(s.page_from <= s.page_to for s in secs)


def test_toc_pdf_uses_toc(tmp_path):
    secs, n = sections_of(pf.with_toc(tmp_path / "a.pdf"))
    assert [s.title for s in secs] == ["Intro", "RSA", "Diffie-Hellman"]
    assert {s.source for s in secs} == {"toc"}
    assert (secs[1].page_from, secs[1].page_to) == (3, 5)
    assert_covers_without_gaps(secs, n)


def test_headings_pdf_uses_font_size(tmp_path):
    secs, n = sections_of(pf.with_headings(tmp_path / "b.pdf"))
    assert [s.title for s in secs] == ["Modular Arithmetic", "Fourier Series", "Signals"]
    assert {s.source for s in secs} == {"headings"}
    assert_covers_without_gaps(secs, n)


def test_plain_pdf_uses_page_windows(tmp_path):
    secs, n = sections_of(pf.plain(tmp_path / "c.pdf", pages=12))
    assert [(s.page_from, s.page_to) for s in secs] == [(1, 5), (6, 10), (11, 12)]
    assert {s.source for s in secs} == {"pages"}
    assert secs[0].title == "Pages 1–5"


def test_toc_starting_late_gets_front_matter(tmp_path):
    p = pf.with_toc(tmp_path / "d.pdf")
    doc = pymupdf.open(p)
    doc.set_toc([[1, "RSA", 3], [1, "Diffie-Hellman", 6]])
    doc.save(tmp_path / "d2.pdf")
    secs, n = sections_of(tmp_path / "d2.pdf")
    assert secs[0].title == "Front matter" and (secs[0].page_from, secs[0].page_to) == (1, 2)
    assert_covers_without_gaps(secs, n)


def test_nested_toc_keeps_leaves_with_level(tmp_path):
    p = pf.with_toc(tmp_path / "e.pdf")
    doc = pymupdf.open(p)
    doc.set_toc([[1, "Part I", 1], [2, "Intro", 1], [2, "RSA", 3], [1, "Part II", 6], [2, "DH", 6]])
    doc.save(tmp_path / "e2.pdf")
    secs, n = sections_of(tmp_path / "e2.pdf")
    assert [(s.title, s.level) for s in secs] == [("Intro", 2), ("RSA", 2), ("DH", 2)]
    assert_covers_without_gaps(secs, n)


def test_images_only_pdf_has_no_text_layer(tmp_path):
    with pymupdf.open(pf.images_only(tmp_path / "f.pdf")) as doc:
        ok, empty = check_text_layer(doc)
    assert not ok and empty == 1.0
    assert "OCRmyPDF" in NO_TEXT_LAYER


def test_few_empty_pages_are_fine(tmp_path):
    with pymupdf.open(pf.mostly_text(tmp_path / "g.pdf", pages=20, empty=2)) as doc:
        ok, empty = check_text_layer(doc)
    assert ok and empty == pytest.approx(0.1)


# ---------- service sections: front/back matter and review blocks of textbooks ----------

@pytest.mark.parametrize("title", [
    "Index", "INDEX", "Contents", "Table of Contents", "Preface", "Chapter Review", "Review Questions",
    "Key Terms", "1.5 Key Terms", "Chapter 3 Review Questions", "Glossary", "References", "Bibliography",
    "Acknowledgments", "Inhaltsverzeichnis", "Stichwortverzeichnis", "Literaturverzeichnis", "Vorwort",
    "Содержание", "Оглавление", "Предметный указатель", "Список литературы", "Контрольные вопросы",
    "Chapter Outline", "Front matter", "Learning Objectives",
])
def test_service_titles_are_recognized(title):
    from most.library.pdf import is_service_title
    assert is_service_title(title)


@pytest.mark.parametrize("title", [
    "14.2 Cybersecurity Deep Dive", "Indexing and Hashing", "Index Structures in Databases",
    "Review of Linear Algebra", "Appendix A: Network Design Application of Algorithms", "Introduction",
    "Chapter 1 Introduction to Computer Science", "Exercise 2.1", "Problem 4", "Задача 5", "Aufgabe 3",
    "Matrices and Linear Transformations", "Введение", "Einleitung",
])
def test_content_titles_are_not_service(title):
    from most.library.pdf import is_service_title
    assert not is_service_title(title)


def test_leaves_keep_the_titles_of_their_parents(tmp_path):
    secs, n = sections_of(pf.nested_script(tmp_path / "s.pdf"))
    by = {s.title: s for s in secs}
    assert by["Definition"].path == ("Grundlagen", "Rechensysteme")
    assert by["Struktur von Rechensystemen"].path == ("Grundlagen", "Rechensysteme")
    assert by["Prozesse"].path == ("Grundlagen",)
    assert by["Front matter"].path == ()
    assert_covers_without_gaps(secs, n)


def test_back_matter_left_out_of_the_toc_gets_its_own_service_section(tmp_path):
    secs, n = sections_of(pf.nested_script(tmp_path / "s.pdf"))
    assert secs[-1].title == "Listings" and secs[-1].page_from == 4 and is_service_title("Listings")
    assert secs[-2].title == "Prozesse" and secs[-2].page_to == 3
    assert_covers_without_gaps(secs, n)


def test_closing_slides_and_lists_are_service_titles():
    assert all(is_service_title(t) for t in ["Fragen?", "Questions?", "Vielen Dank!", "Thank you!", "Agenda",
                                             "Abbildungsverzeichnis", "List of Figures", "Abkürzungsverzeichnis"])
    assert not any(is_service_title(t) for t in ["Fragen der Synchronisation", "Zusammenfassung: Füllen Sie die Tabelle"])


def test_document_title_skips_generic_or_foreign_metadata(tmp_path):
    with pymupdf.open(pf.nested_script(tmp_path / "s.pdf")) as doc:
        assert document_title(doc, "gbs_skript") == "Grundlagen: Betriebssysteme und Systemsoftware"
    with pymupdf.open(pf.slide_deck(tmp_path / "d.pdf")) as doc:
        assert document_title(doc, "deck") == "IT-Sicherheit (IN0042)"


def test_document_title_keeps_metadata_the_cover_confirms_or_cannot_check(tmp_path):
    doc = pymupdf.open()
    doc.set_metadata({"title": "Introduction to Computer Science"})
    doc.new_page().insert_text((72, 100), "Introduction to Computer Science", fontsize=24)
    assert document_title(doc, "file") == "Introduction to Computer Science"
    blank = pymupdf.open()
    blank.set_metadata({"title": "Operating Systems Concepts"})
    blank.new_page()
    assert document_title(blank, "file") == "Operating Systems Concepts"
    bare = pymupdf.open()
    bare.new_page()
    assert document_title(bare, "lecture_notes-03") == "lecture notes-03"


def test_latex_color_left_in_a_bookmark_title_is_dropped(tmp_path):
    doc = pymupdf.open()
    for _ in range(2):
        doc.new_page().insert_text((72, 100), "Vertraulichkeit heißt, dass nur Berechtigte lesen können.")
    doc.set_toc([[1, "Vertraulichkeit (engl.: blue!70confidentially)", 1], [1, "Integrität (engl.: red!50!blackintegrity)", 2]])
    assert [s.title for s in extract_sections(doc)] == ["Vertraulichkeit (engl.: confidentially)",
                                                        "Integrität (engl.: integrity)"]
