from __future__ import annotations

from pathlib import Path

import pypdf

import box_set
from epub_source import Entry

DEPTH = 4


def text_of(document, place: int) -> str:
    import pypdfium2

    try:
        page = document[place]
        words = page.get_textpage()
        text = words.get_text_range()
        words.close()
        page.close()
    except (pypdfium2.PdfiumError, OSError):
        return ""
    return text


def contents_of(document) -> list[Entry]:
    import pypdfium2

    found = []
    for mark in document.get_toc(max_depth=DEPTH):
        try:
            title, place = " ".join((mark.get_title() or "").split()), mark.get_dest().get_index()
        except (pypdfium2.PdfiumError, AttributeError, ValueError):
            continue
        if title and place is not None:
            found.append(Entry(title, mark.level, str(place), ""))
    return found


def find(document, names: list[str]) -> list[box_set.Book]:
    contents = contents_of(document)
    if len(contents) < 2:
        return []
    return box_set.find_in(box_set.Reading([str(place) for place in range(len(document))], lambda place: text_of(document, place)), contents, names)


def write(source: pypdf.PdfReader, book: box_set.Book, target: Path) -> None:
    made = pypdf.PdfWriter()
    made.append(source, pages=(book.first, book.last), import_outline=True)
    made.add_metadata({"/Title": book.title})
    made.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
    made.write(target)


def check(document, book: box_set.Book, target: Path) -> None:
    import pypdfium2

    made = pypdfium2.PdfDocument(target)
    try:
        if len(made) != book.last - book.first:
            raise box_set.WordsLost(book.title)
        for place in range(len(made)):
            if text_of(made, place) != text_of(document, book.first + place) or made.get_page_size(place) != document.get_page_size(book.first + place):
                raise box_set.WordsLost(f"{book.title}: page {place + 1}")
    finally:
        made.close()
