"""Generate synthetic PDFs for the Library markup acceptance checks."""

import argparse
import tomllib
from pathlib import Path

import pymupdf


CASES = Path(__file__).with_name("markup_cases.toml")


def load_cases() -> dict:
    with CASES.open("rb") as source:
        return tomllib.load(source)


def write_fixture(output: Path) -> tuple[Path, Path]:
    cases = load_cases()
    textbook = cases["textbook"]
    worksheet = cases["worksheet"]
    output.mkdir(parents=True, exist_ok=True)
    book_path = output / "markup-textbook.pdf"
    sheet_path = output / "markup-worksheet.pdf"
    for path in (book_path, sheet_path):
        if path.exists():
            raise FileExistsError(f"Fixture already exists: {path}")

    with pymupdf.open() as pdf:
        toc = []
        for number, section in enumerate(textbook["sections"], start=1):
            page = pdf.new_page()
            page.insert_text((72, 60), section["title"], fontsize=16)
            remaining = page.insert_textbox(pymupdf.Rect(72, 85, 520, 200), section["text"], fontsize=11)
            if remaining < 0:
                raise ValueError(f"Fixture text does not fit: {section['title']}")
            toc.append([1, section["title"], number])
        pdf.set_metadata({"title": textbook["title"]})
        pdf.set_toc(toc)
        pdf.save(book_path)

    with pymupdf.open() as pdf:
        toc = []
        for number, spec in enumerate(worksheet["pages"], start=1):
            page = pdf.new_page()
            page.insert_text((72, 60), spec["title"], fontsize=16)
            for block in spec["blocks"]:
                page.insert_text((72, block["y"]), block["text"], fontsize=11)
            toc.append([1, spec["title"], number])
        pdf.set_metadata({"title": worksheet["title"]})
        pdf.set_toc(toc)
        pdf.save(sheet_path)

    return book_path, sheet_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    for generated in write_fixture(parser.parse_args().output):
        print(generated)
