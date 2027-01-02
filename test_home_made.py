from __future__ import annotations

import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "babel"))

import home_made

OFFICE, BOOK = (612, 792), (360, 539)
IMPRINT = "First published 1987 by Lantern Press. All rights reserved. ISBN 0-306-40615-2"
WORDS = "The wick is cut before the oil is poured, and the glass is warmed by hand."
ADDRESS = "http://lanterns.example/works/wick.htm (36 of 38) [23/08/2000 17:02:00]"


def made_pdf(texts: list[str], paper=BOOK, maker: str = "") -> bytes:
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    book = PdfWriter()
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})
    for text in texts:
        page = book.add_blank_page(*paper)
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F"): font})})
        drawn = DecodedStreamObject()
        said = text.replace("(", "\\(").replace(")", "\\)")
        drawn.set_data(f"BT /F 9 Tf 20 300 Td ({said}) Tj ET".encode() if text else b"")
        page[NameObject("/Contents")] = drawn
    book.add_metadata({"/Producer": maker})
    data = io.BytesIO()
    book.write(data)
    return data.getvalue()


def made_epub(*texts: str) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for number, text in enumerate(texts):
            archive.writestr(f"{number}.xhtml", f"<p>{text}</p>")
    return data.getvalue()


class HomeMade(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def told(self, data: bytes, extension: str = "pdf") -> bool:
        path = self.folder / "incoming"
        path.write_bytes(data)
        return home_made.is_home_made(path, extension)

    def test_a_book_of_a_publisher_is_good(self):
        pages = [WORDS, IMPRINT, *[WORDS] * 40]
        self.assertFalse(self.told(made_pdf(pages)))
        self.assertFalse(self.told(made_pdf(pages, OFFICE)))
        self.assertFalse(self.told(made_pdf([WORDS] * 42)))
        self.assertFalse(self.told(made_pdf([WORDS] * 42, OFFICE, "Adobe InDesign CS5 (7.0)")))

    def test_a_scan_without_words_is_not_judged(self):
        self.assertFalse(self.told(made_pdf([""] * 30, OFFICE)))

    def test_a_typescript_on_office_paper_is_home_made(self):
        for paper in (OFFICE, OFFICE[::-1], (595, 842), (612, 1008)):
            self.assertTrue(self.told(made_pdf([WORDS] * 42, paper)))
        self.assertTrue(self.told(made_pdf([WORDS] * 3, OFFICE)))

    def test_a_printed_website_is_home_made_on_each_paper(self):
        pages = [IMPRINT, *[f"{WORDS} {ADDRESS}"] * 40]
        self.assertTrue(self.told(made_pdf(pages)))
        self.assertFalse(self.told(made_pdf([IMPRINT, f"{WORDS} {ADDRESS}", *[WORDS] * 40])))

    def test_a_conversion_shows_its_program(self):
        pages = [IMPRINT, *[WORDS] * 40]
        self.assertTrue(self.told(made_pdf(pages, OFFICE, "calibre 2.15.0 [http://calibre-ebook.com]")))
        self.assertFalse(self.told(made_pdf(pages, BOOK, "calibre 2.15.0 [http://calibre-ebook.com]")))

    def test_an_epub_needs_an_imprint_in_one_of_its_parts(self):
        self.assertFalse(self.told(made_epub(*[WORDS] * 30, IMPRINT, *[WORDS] * 30), "epub"))
        self.assertTrue(self.told(made_epub(*[WORDS] * 30), "epub"))

    def test_what_cannot_be_read_is_left_to_the_vault(self):
        for extension in ("pdf", "epub", "djvu", ""):
            self.assertFalse(self.told(b"%PDF-1.4 made-up", extension))


if __name__ == "__main__":
    unittest.main()
