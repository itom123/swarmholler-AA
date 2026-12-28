from __future__ import annotations

import functools
import hashlib
import logging
import sqlite3
from pathlib import Path
from typing import NamedTuple

from pypdf import PdfReader

import epub_source
import reading_shelf
import vault

LOG = logging.getLogger("editions")
NEAR = 1.0
NOT_THE_BOOK = (".opf", ".ncx")


class Look(NamedTuple):
    size: tuple[float, float, int]
    words: str
    pictures: list[str]


class Print:
    def __init__(self, path: Path):
        self.reader = PdfReader(path)
        self.count = len(self.reader.pages)
        self.page = functools.cache(self._page)

    def _page(self, number: int) -> Look:
        page = self.reader.pages[number - 1]
        things = (page.get("/Resources") or {}).get_object().get("/XObject")
        pictures = [thing.get_object() for thing in things.get_object().values()] if things else []
        return Look(
            (float(page.cropbox.width), float(page.cropbox.height), page.rotation), "".join((page.extract_text() or "").split()),
            sorted(hashlib.sha256(one._data).hexdigest() for one in pictures if one.get("/Subtype") == "/Image"),
        )


def _is_same(before: Look, after: Look) -> bool:
    if any(abs(old - new) > NEAR for old, new in zip(before.size, after.size)):
        return False
    is_same_picture = bool(before.pictures) and before.pictures == after.pictures
    return bool(before.words) and before.words == after.words or is_same_picture and before.words in after.words


def _content(path: Path) -> tuple[list, dict]:
    with epub_source.Epub(path) as epub:
        files = {
            name: entry.CRC for name, entry in epub.names.items()
            if not name.startswith("META-INF/") and not name.endswith(NOT_THE_BOOK) and name not in ("mimetype", epub.cover)
        }
        return epub.spine, files


def keeps_its_pages(before: Path, after: Path, extension: str, noted: list[set[int]]) -> list[bool]:
    try:
        if extension == "epub":
            return [_content(before) == _content(after)] * len(noted)
        if extension == "pdf":
            old, new = Print(before), Print(after)
            return [
                old.count == new.count and all(1 <= number <= old.count and _is_same(old.page(number), new.page(number)) for number in pages)
                for pages in noted
            ]
    except Exception as problem:
        LOG.warning("Two editions could not be compared: %s", type(problem).__name__)
    return [False] * len(noted)


def page_count(path: Path, extension: str) -> int | None:
    try:
        return len(PdfReader(path).pages) if extension == "pdf" else None
    except Exception:
        return None


def make_room_for(api, conn: sqlite3.Connection, item_id: str, after: Path, sha256: str) -> None:
    item = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
    stored = conn.execute("SELECT * FROM item_files WHERE item_id=?", (item_id,)).fetchone()
    before = Path(api._long_path(api.resolve_storage_path(stored["storage_key"])))
    readers = reading_shelf.noted(conn, item, stored["sha256"]) if stored["sha256"] != sha256 and before.is_file() else {}
    if not readers:
        return
    for user_id, is_same in zip(readers, keeps_its_pages(before, after, stored["extension"], [*readers.values()])):
        if not is_same:
            vault.part(api, conn, conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone(), item)
            LOG.info("A reader keeps the edition with the notes: %s", item_id)
