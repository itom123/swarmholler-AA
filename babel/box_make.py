from __future__ import annotations

import contextlib
import json
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))

import box_set  # noqa: E402
import closed_browser  # noqa: E402
import cover_choice  # noqa: E402
import cover_make  # noqa: E402
from epub_source import Epub, Unreadable  # noqa: E402

LEAST_HEIGHT = 400
SHAPE = (1.15, 1.95)
ONE_BOOK = "one book"


def is_cover(look: dict | None) -> bool:
    return bool(look) and look["height"] >= LEAST_HEIGHT and SHAPE[0] < look["height"] / look["width"] < SHAPE[1] and not cover_choice.is_title_page({**look, "source": "file"})


def covers_of(cuts: list[box_set.Cut]) -> list[str | None]:
    asked = [(number, name) for number, cut in enumerate(cuts) for name in cut.front_pictures()]
    found: list[str | None] = [None] * len(cuts)
    with contextlib.suppress(closed_browser.Trouble, closed_browser.NoBrowser, OSError):
        for (number, name), look in zip(asked, cover_make.seen_together([cuts[number].files[name] for number, name in asked]) if asked else []):
            if not found[number] and is_cover(look):
                found[number] = name
    return found


def of_epub(source: Path, folder: Path, names: list[str]) -> list[dict]:
    with Epub(source) as epub:
        cuts = [box_set.Cut(epub, book) for book in box_set.find(epub, names)]
        for number, (cut, cover) in enumerate(zip(cuts, covers_of(cuts))):
            target = folder / f"{number}.epub"
            cut.write(target, cover)
            cut.check(target)
        return [{"title": cut.book.title, "file": f"{number}.epub", "pages": None} for number, cut in enumerate(cuts)]


def of_pdf(source: Path, folder: Path, names: list[str], library: str) -> list[dict]:
    if library:
        sys.path.append(library)
    import pypdf
    import pypdfium2

    import box_pdf

    document = pypdfium2.PdfDocument(source)
    books = box_pdf.find(document, names)
    whole = pypdf.PdfReader(source) if books else None
    for number, book in enumerate(books):
        target = folder / f"{number}.pdf"
        box_pdf.write(whole, book, target)
        box_pdf.check(document, book, target)
    return [{"title": book.title, "file": f"{number}.pdf", "pages": book.last - book.first} for number, book in enumerate(books)]


def main(source: str, extension: str, folder: str, names: str, library: str = "") -> int:
    try:
        made = of_epub(Path(source), Path(folder), json.loads(names)) if extension == "epub" else of_pdf(Path(source), Path(folder), json.loads(names), library)
        answer = {"books": made} if made else {"whole": ONE_BOOK}
    except box_set.WordsLost as problem:
        answer = {"whole": f"words would be lost: {problem}"}
    except Unreadable as problem:
        answer = {"whole": str(problem)}
    print(json.dumps(answer), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:6]))
