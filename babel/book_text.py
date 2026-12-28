from __future__ import annotations

import html
import json
import re
import sys
import unicodedata
import zipfile
from pathlib import Path

FRONT_PAGES = 8
BACK_PAGES = 3
PAGE_LETTERS = 6000
PASSAGES = 60
PASSAGE_LETTERS = 40
MOST_FILE = 64 * 1024 ** 2
_PAGE = re.compile(r"(?i)\.x?html?$")
_UNSEEN = re.compile(r"(?is)<(script|style|head)\b.*?</\1\s*>")


def letters(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).casefold()
    return "".join(mark for mark in plain if mark.isalpha())


def of_pdf(path: Path) -> tuple[list[str], str]:
    import pypdfium2

    document = pypdfium2.PdfDocument(path)
    pages = []
    for number in range(len(document)):
        try:
            pages.append(document[number].get_textpage().get_text_range())
        except pypdfium2.PdfiumError:
            pages.append("")
    return pages, ""


def of_epub(path: Path) -> tuple[list[str], str]:
    with zipfile.ZipFile(path) as book:
        entries = [entry for entry in book.infolist() if entry.file_size <= MOST_FILE]
        pages = [" ".join(html.unescape(re.sub(r"<[^>]+>", " ", _UNSEEN.sub(" ", book.read(entry).decode("utf-8", "replace")))).split()) for entry in entries if _PAGE.search(entry.filename)]
        about = next((book.read(entry).decode("utf-8", "replace") for entry in entries if entry.filename.endswith(".opf")), "")
    return pages, about


def of(path: Path) -> tuple[list[str], str]:
    with path.open("rb") as stream:
        start = stream.read(4)
    return of_epub(path) if start[:2] == b"PK" else of_pdf(path)


def passages(text: str) -> list[str]:
    room = len(text) - PASSAGE_LETTERS
    if room < PASSAGE_LETTERS:
        return [text] if len(text) >= PASSAGE_LETTERS else []
    count = min(PASSAGES, room // PASSAGE_LETTERS)
    return [text[start:start + PASSAGE_LETTERS] for start in (int((step + 0.5) * room / count) for step in range(count))]


def read(path: Path) -> dict:
    pages, about = of(path)
    whole = letters(" ".join(pages))
    shown = [*range(min(len(pages), FRONT_PAGES)), *range(max(FRONT_PAGES, len(pages) - BACK_PAGES), len(pages))]
    return {
        "pages": len(pages), "front": [pages[number][:PAGE_LETTERS] for number in shown], "about": about[:PAGE_LETTERS],
        "letters": len(whole), "passages": passages(whole), "is_pdf": not about and path.suffix.lower() != ".epub",
    }


def share(path: Path, wanted: list[str]) -> dict:
    pages, _ = of(path)
    whole = letters(" ".join(pages))
    return {"pages": len(pages), "letters": len(whole), "share": sum(passage in whole for passage in wanted) / max(1, len(wanted))}


def main(library: str, task: str, path: str) -> None:
    if library:
        sys.path.append(library)
    answer = read(Path(path)) if task == "read" else share(Path(path), json.loads(sys.stdin.buffer.read()))
    sys.stdout.buffer.write(json.dumps(answer, ensure_ascii=False).encode("utf-8", "replace"))


if __name__ == "__main__":
    main(*sys.argv[1:4])
