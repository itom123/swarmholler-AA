from __future__ import annotations

import base64
import html
import json
import re
import sys
import unicodedata
import zipfile
import zlib
from collections import Counter
from pathlib import Path
from statistics import median

FRONT_PAGES = 8
BACK_PAGES = 3
PAGE_LETTERS = 6000
PASSAGES = 60
PASSAGE_LETTERS = 40
MOST_FILE = 64 * 1024 ** 2
MARK_WORDS, ONE_OF = 8, 64
REOPENED_AFTER = 300
PAGE_WORDS, PAGE_ROOM, LEAST_PAGE, LEAST_INSIDE = 5, 15, 60, 0.3
_WIDE = "\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af"
_WORD = re.compile(rf"[{_WIDE}]|[^\W\d_{_WIDE}]+")
_BROKEN = re.compile(r"-\s*\n\s*")
_PAGE = re.compile(r"(?i)\.x?html?$")
_UNSEEN = re.compile(r"(?is)<(script|style|head)\b.*?</\1\s*>")
CALIBRE, CALIBRE_CODE = "META-INF/calibre_bookmarks.txt", "encoding=json+base64:"
DRAWN = (1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15)


def letters(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).casefold()
    return "".join(mark for mark in plain if mark.isalpha())


def of_pdf(path: Path) -> tuple[list[str], str]:
    import pypdfium2

    document = pypdfium2.PdfDocument(path)
    pages = []
    for number in range(len(document)):
        if number and number % REOPENED_AFTER == 0:
            document.close()
            document = pypdfium2.PdfDocument(path)
        try:
            page = document[number]
            text = page.get_textpage()
            pages.append(text.get_text_range())
            text.close()
            page.close()
        except (pypdfium2.PdfiumError, OSError):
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


def every_page(path: Path) -> dict:
    return {"pages": of(path)[0]}


def words_of(text: str) -> list[bytes]:
    return [word.encode("utf-8") for word in _WORD.findall(unicodedata.normalize("NFKD", _BROKEN.sub("", text)).casefold())]


def runs(words: list[bytes], length: int) -> list[int]:
    return [zlib.crc32(b" ".join(words[start:start + length])) for start in range(len(words) - length + 1)]


def marks(path: Path) -> dict:
    pages, _ = of(path)
    words = words_of(" ".join(pages))
    return {"pages": len(pages), "words": len(words), "marks": sorted({one for one in runs(words, MARK_WORDS) if one % ONE_OF == 0})}


def is_same_page(part: list[int], whole: list[int]) -> bool:
    known = set(whole)
    shared = [place for place, one in enumerate(part) if one in known]
    if not shared:
        return False
    first, last = whole.index(part[shared[0]]), len(whole) - 1 - whole[::-1].index(part[shared[-1]])
    return abs(shared[0] - first) <= PAGE_ROOM and abs((len(part) - shared[-1]) - (len(whole) - last)) <= PAGE_ROOM


def ends(pages: list[str]) -> list[str]:
    return [page[:PAGE_LETTERS] for page in (pages if len(pages) <= FRONT_PAGES + BACK_PAGES else pages[:FRONT_PAGES] + pages[-BACK_PAGES:])]


def same(path: Path, whole: Path) -> dict:
    texts, others = of(path)[0], of(whole)[0]
    parts, wholes = ([runs(words_of(page), PAGE_WORDS) for page in pages] for pages in (texts, others))
    at: dict[int, set[int]] = {}
    for number, page in enumerate(wholes):
        for one in page:
            at.setdefault(one, set()).add(number)
    inside, equal, long = [], 0, [page for page in parts if len(page) >= LEAST_PAGE]
    for page in long:
        inside.append(sum(one in at for one in page) / len(page))
        counts = Counter(number for one in set(page) for number in at.get(one, ()))
        equal += bool(counts) and inside[-1] >= LEAST_INSIDE and is_same_page(page, wholes[counts.most_common(1)[0][0]])
    return {
        "pages": len(texts), "pages_of_the_whole": len(others), "inside": median(inside) if inside else 0.0, "same": equal / len(long) if long else 0.0,
        "front": ends(texts), "front_of_the_whole": ends(others),
    }


def share(path: Path, wanted: list[str]) -> dict:
    pages, _ = of(path)
    whole = letters(" ".join(pages))
    return {"pages": len(pages), "letters": len(whole), "share": sum(passage in whole for passage in wanted) / max(1, len(wanted))}


def noted_by_calibre(path: Path) -> int:
    if not zipfile.is_zipfile(path):
        return 0
    with zipfile.ZipFile(path) as book:
        said = book.read(CALIBRE).decode("utf-8", "replace") if CALIBRE in book.namelist() else ""
    if not said.startswith(CALIBRE_CODE):
        return 0
    notes = json.loads(base64.b64decode(said.partition("\n")[2]))
    return sum(note.get("type") in ("highlight", "bookmark") and not note.get("removed") for note in notes)


def drawn(path: Path) -> dict:
    if path.suffix.lower() != ".pdf":
        return {"drawn": noted_by_calibre(path)}
    import pypdfium2
    from pypdfium2 import raw

    count, book = 0, pypdfium2.PdfDocument(path)
    for number in range(len(book)):
        try:
            page = book[number]
        except pypdfium2.PdfiumError:
            continue
        for index in range(raw.FPDFPage_GetAnnotCount(page)):
            note = raw.FPDFPage_GetAnnot(page, index)
            count += raw.FPDFAnnot_GetSubtype(note) in DRAWN
            raw.FPDFPage_CloseAnnot(note)
    return {"drawn": count}


def main(library: str, task: str, path: str) -> None:
    if library:
        sys.path.append(library)
    if task in ("read", "marks", "drawn", "pages"):
        answer = {"read": read, "marks": marks, "drawn": drawn, "pages": every_page}[task](Path(path))
    else:
        wanted = json.loads(sys.stdin.buffer.read())
        answer = same(Path(path), Path(wanted[0])) if task == "same" else share(Path(path), wanted)
    sys.stdout.buffer.write(json.dumps(answer, ensure_ascii=False).encode("utf-8", "replace"))


if __name__ == "__main__":
    main(*sys.argv[1:4])
