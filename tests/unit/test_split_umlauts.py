"""#73: pdflatex sets ä as the accent and the letter, so the text layer says «L¨ange», «Zus¨atzlich», «¨Ubersicht»
(FinalSkript: 912 of 29 188 words). Our word form (NFKC) made it «L ̈ange» - a broken word in chunks, titles, terms and
embeddings. The library joins a diaeresis with the vowel after it when reading the PDF."""
import pymupdf
import pytest

from most.library.ingest import ingest_pdf
from most.library.layout import join_umlauts
from most.models.fake import FakeEmbedder
from most.store.db import open_db
from most.store.index import VectorIndex

TEXT = ("Zus¨atzlich bestimmt die L¨ange der Kette, wie gew¨ahlt wird. Die Schl¨ussel werden ¨uber eine "
        "Zertifizierungsstelle ausgegeben, und jede Pr¨ufung folgt der Kette bis zur Wurzel. ") * 6


@pytest.mark.parametrize("raw, joined", [
    ("L¨ange", "Länge"), ("Zus¨atzlich", "Zusätzlich"), ("¨Ubersicht", "Übersicht"), ("gew¨ahlt", "gewählt"),
    ("Gr¨oße", "Größe"), ("¨Offentlich", "Öffentlich"), ("na¨ıve", "naïve"),
])
def test_a_diaeresis_goes_onto_its_vowel(raw, joined):
    assert join_umlauts(raw) == joined


@pytest.mark.parametrize("text", [
    "ausgetauscht¨, Prozesskontext",  # a stray mark (a typo in the owner's script) stays where it is
    "x¨t", "¨ a", "Länge", "it´s",    # no vowel right after it; already joined; an acute is never touched
])
def test_nothing_else_changes(text):
    assert join_umlauts(text) == text


def pdf(path):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 90), "¨Ubersicht", fontsize=22)
    page.insert_textbox(pymupdf.Rect(72, 120, 540, 700), TEXT, fontsize=10)
    page = doc.new_page()
    page.insert_text((72, 90), "Gr¨oße der Schl¨ussel", fontsize=22)
    page.insert_textbox(pymupdf.Rect(72, 120, 540, 700), TEXT, fontsize=10)
    doc.save(path)
    return path


def test_a_latex_pdf_reaches_the_library_with_whole_words(tmp_path):
    db = open_db(tmp_path / "most.db")
    emb = FakeEmbedder()
    ingest_pdf(pdf(tmp_path / "skript.pdf"), "Physik", db, emb, VectorIndex(tmp_path, emb.model_id))
    titles = [t for (t,) in db.execute("select title from section order by ord")]
    text = " ".join(t for (t,) in db.execute("select text from chunk"))
    assert "Übersicht" in titles and "Größe der Schlüssel" in titles
    assert "Länge" in text and "Zusätzlich" in text and "über" in text and "¨" not in text
