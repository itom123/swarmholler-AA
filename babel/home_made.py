from __future__ import annotations

import contextlib
import logging
import re
import time
from pathlib import Path

import book_text
import imprint

OFFICE_PAPER, NEAR = ((612, 792), (595, 842), (612, 1008)), 3
CONVERTED = re.compile(r"calibre|web capture|wkhtmltopdf|htmldoc|online2pdf|click to convert", re.I)
DESIGNED = re.compile(r"indesign|quark", re.I)
STAMP = re.compile(r"(?:https?://|www\.)\S+[^\n]{0,40}(?:\d{1,2}[/.]\d{1,2}[/.]\d{2,4}|\d+ of \d+)", re.I)
FRONT, BACK, BETWEEN = 14, 8, 10
IMPRINT, IMPRINT_OF_EPUB, STAMPED = 3, 2, 0.3
LONGEST_SECONDS = 20.0

logging.getLogger("pypdf").setLevel(logging.CRITICAL)


def is_office_paper(wide: float, high: float) -> bool:
    short, long = sorted((wide, high))
    return any(abs(short - one) <= NEAR and abs(long - other) <= NEAR for one, other in OFFICE_PAPER)


def places(count: int) -> list[int]:
    between = range(FRONT, count - BACK, max(1, (count - FRONT - BACK) // BETWEEN))
    return sorted({*range(min(FRONT, count)), *list(between)[:BETWEEN], *range(max(0, count - BACK), count)})


def signs_of(texts: dict[int, str], count: int) -> tuple[int, float]:
    ends = [text for place, text in texts.items() if place < FRONT or place >= count - BACK]
    read = [text for text in texts.values() if text.strip()]
    return max(map(imprint.score, ends), default=0), sum(bool(STAMP.search(text)) for text in read) / max(1, len(read))


def is_home_made_pdf(path: Path) -> bool:
    import pypdf

    with path.open("rb") as stream:
        book, texts, end = pypdf.PdfReader(stream), {}, time.monotonic() + LONGEST_SECONDS
        count = len(book.pages)
        for place in places(count):
            if time.monotonic() > end:
                return False
            with contextlib.suppress(Exception):
                texts[place] = book.pages[place].extract_text() or ""
        if not any(text.strip() for text in texts.values()):
            return False
        printed, stamped = signs_of(texts, count)
        papers = [book.pages[place].cropbox for place in places(count) if FRONT <= place < count - BACK] or [book.pages[count // 2].cropbox]
        on_office_paper = 2 * sum(is_office_paper(float(box.width), float(box.height)) for box in papers) > len(papers)
        said = book.metadata or {}
        makers = f"{said.get('/Producer')} {said.get('/Creator')}"
        return stamped >= STAMPED or on_office_paper and not DESIGNED.search(makers) and (printed < IMPRINT or bool(CONVERTED.search(makers)))


def is_home_made_epub(path: Path) -> bool:
    parts, _ = book_text.of_epub(path)
    return any(parts) and max(map(imprint.score, parts)) < IMPRINT_OF_EPUB


def is_home_made(path: Path, extension: str) -> bool:
    look = {"pdf": is_home_made_pdf, "epub": is_home_made_epub}.get(extension)
    try:
        return bool(look and look(path))
    except Exception:
        logging.getLogger("orders").info("A copy could not be looked at", exc_info=True)
        return False
