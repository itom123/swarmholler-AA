from __future__ import annotations

import os
import re
import time
from typing import Callable, NamedTuple
from urllib.parse import quote

import httpx

import catalogue
import weread
from cover_choice import STORE
from imprint import imprint

PICTURES = os.environ.get("BABEL_COVER_PICTURES_URL", "https://covers.openlibrary.org").rstrip("/")
SHOP = os.environ.get("BABEL_COVER_SHOP_URL", "https://images-na.ssl-images-amazon.com").rstrip("/")
ARCHIVE = os.environ.get("BABEL_COVER_ARCHIVE_URL", "https://archive.org").rstrip("/")
MOST_ISBNS = 6
MOST_EDITIONS = 6
MOST_PICTURES = 4
MOST_BYTES = 12 * 1024 ** 2
LEAST_BYTES = 1500
LEAST_NAME = 4
WAIT_SECONDS = 25
OF_LIBRARY = re.compile(r"^[a-z]{4,}")
SMALL = {"the", "a", "an", "of", "and", "in", "on", "to", "for", "der", "die", "das", "le", "la", "les", "vol", "volume"}
COMMON = {"press", "university", "books", "publishing", "publishers", "verlag", "company", "editions", "house", "group", "ltd", "inc", "the", "and", "co", "sons"}


class Edition(NamedTuple):
    isbn: str
    title: str
    year: int | None
    publisher: str
    covers: tuple[int, ...]
    copy: str
    is_named: bool = True
    picture: str = ""


class Picture(NamedTuple):
    source: str
    isbn: str
    data: bytes


def isbn10(isbn: str) -> str | None:
    if len(isbn) == 10:
        return isbn
    if not isbn.startswith("978"):
        return None
    body = isbn[3:12]
    rest = (11 - sum(int(digit) * (10 - place) for place, digit in enumerate(body)) % 11) % 11
    return body + ("X" if rest == 10 else str(rest))


def isbn13(isbn: str) -> str:
    if len(isbn) == 13:
        return isbn
    body = "978" + isbn[:9]
    return body + str(-sum(int(digit) * (3 if place % 2 else 1) for place, digit in enumerate(body)) % 10)


def isbns_of(item: dict, pages: list[str]) -> list[str]:
    known = re.sub(r"[^\dX]", "", str(item.get("isbn") or "").upper())
    listed = list(dict.fromkeys(isbn13(isbn) for isbn in catalogue.printed_isbns(imprint(pages))))[:MOST_ISBNS]
    if not catalogue.valid_isbn(known):
        return listed
    return listed if isbn13(known) in listed else [isbn13(known)]


def title_words(title: str) -> set[str]:
    return {word for word in catalogue.words(title) if word not in SMALL}


def is_same_title(ours: str, theirs: str) -> bool:
    if catalogue.folded(ours) == catalogue.folded(theirs):
        return True
    for one, two in ((ours, theirs), (ours.split(":")[0], theirs.split(":")[0]), (ours, theirs.split(":")[0]), (ours.split(":")[0], theirs)):
        mine, other = title_words(one), title_words(two)
        shared = len(mine & other)
        if shared and shared >= 0.8 * max(len(mine), len(other)):
            return True
    short, long = sorted((catalogue.folded(ours.split(":")[0]), catalogue.folded(theirs)), key=len)
    return len(title_words(short)) >= 2 and long.startswith(f"{short} ") and not re.match(r"(?:vol|volume|part|book|band|tome|[ivx]+|\d+)\b", long[len(short) + 1:])


def edition_of(isbn: str, entry: dict) -> Edition:
    title = f"{entry.get('title') or ''} {entry.get('subtitle') or ''}".strip()
    copy = str(entry.get("ocaid") or "")
    return Edition(
        isbn, title, catalogue.first_year(entry.get("publish_date")), next(iter(entry.get("publishers") or []), "") or "",
        tuple(number for number in entry.get("covers") or [] if isinstance(number, int) and number > 0)[:MOST_PICTURES], copy if OF_LIBRARY.match(copy) and not copy.startswith("pdfy") else "")


def by_isbns(isbns: list[str]) -> list[Edition]:
    if not isbns:
        return []
    found = catalogue.ask(f"{catalogue.open_library()}/api/books", bibkeys=",".join(f"ISBN:{isbn}" for isbn in isbns), format="json", jscmd="details") or {}
    return [edition_of(isbn, found.get(f"ISBN:{isbn}", {}).get("details") or {}) for isbn in isbns]


def is_of_entry(edition: Edition, item: dict) -> bool:
    return bool(item.get("year") and item.get("publisher") and edition.year == item["year"] and edition.publisher) and catalogue.same_house(item["publisher"], edition.publisher)


def is_printed(edition: Edition, text: str) -> bool:
    if not edition.year or not catalogue.year_is_printed(edition.year, text):
        return False
    house = catalogue.words(edition.publisher) - COMMON
    return bool(house) and house <= catalogue.words(text)


def by_imprint(item: dict, pages: list[str]) -> list[Edition]:
    text, title, authors = imprint(pages), str(item.get("title") or ""), item.get("authors") or []
    if not authors or not text.strip() and not (item.get("year") and item.get("publisher")):
        return []
    query = {"title": title.split(":")[0], "author": authors[0], "limit": 4, "fields": "key,title,subtitle,author_name"}
    found = []
    for work in (catalogue.ask(f"{catalogue.open_library()}/search.json", **query) or {}).get("docs", []):
        if not is_same_title(title, f"{work.get('title') or ''} {work.get('subtitle') or ''}") or not catalogue.surnames(authors) & catalogue.surnames(work.get("author_name")):
            continue
        listed = catalogue.ask(f"{catalogue.open_library()}{quote(work['key'])}/editions.json", limit=200) or {}
        for entry in listed.get("entries", []):
            edition = edition_of(catalogue.best_isbn([*(entry.get("isbn_13") or []), *(entry.get("isbn_10") or [])]) or "", entry)
            if (edition.covers or edition.isbn) and is_same_title(title, edition.title or title) and (is_of_entry(edition, item) if item.get("year") and item.get("publisher") else is_printed(edition, text)):
                found.append(edition)
    latest = max((edition.year for edition in found), default=None)
    return [edition for edition in found if edition.year == latest][:MOST_EDITIONS]


def fetch(url: str) -> bytes | None:
    for pause in (0, 2):
        time.sleep(pause)
        try:
            with httpx.stream("GET", url, headers={"User-Agent": catalogue.AGENT}, follow_redirects=True, timeout=WAIT_SECONDS) as answer:
                if answer.status_code in (400, 404, 410):
                    return None
                if answer.status_code != 200:
                    continue
                data = b""
                for block in answer.iter_bytes():
                    data += block
                    if len(data) > MOST_BYTES:
                        return None
                return data if len(data) >= LEAST_BYTES else None
        except httpx.TransportError:
            continue
    raise catalogue.Unreachable(url.split("/")[2])


def pictures_of(edition: Edition, get: Callable[[str], bytes | None] = fetch) -> list[Picture]:
    if edition.picture and (data := get(edition.picture)):
        return [Picture(STORE, edition.isbn, data)]
    asked = [("open library", f"{PICTURES}/b/id/{number}-L.jpg") for number in edition.covers]
    short = isbn10(edition.isbn) if edition.isbn else None
    if short:
        asked.append(("shop", f"{SHOP}/images/P/{short}.01._SCLZZZZZZZ_.jpg"))
    found = [Picture(source, edition.isbn, data) for source, url in asked if (data := get(url))]
    if edition.copy and len({picture.source for picture in found}) < 2 and (data := get(f"{ARCHIVE}/download/{quote(edition.copy)}/page/cover_w1000.jpg")):
        found.append(Picture("archive", edition.isbn, data))
    return found


def by_store(isbns: list[str], item: dict) -> Edition | None:
    title = str(item.get("title") or "")
    if len(isbns) != 1 or not weread.is_chinese(title) or not (book := weread.by_isbn(isbns[0], title)):
        return None
    return Edition(isbns[0], book["title"], book["year"], book["publisher"], (), "", picture=book["cover"])


def editions(item: dict, pages: list[str]) -> list[Edition]:
    title = f"{item.get('title') or ''} {item.get('subtitle') or ''}".strip()
    if isbns := isbns_of(item, pages):
        if in_store := by_store(isbns, item):
            return [in_store]
        listed = by_isbns(isbns)
        known = [edition for edition in listed if edition.title and is_same_title(title, edition.title)]
        if known:
            return known
        if item.get("isbn"):
            return [edition._replace(is_named=False) for edition in listed if edition.isbn == isbn13(re.sub(r"[^\dX]", "", item["isbn"].upper()))]
        if unknown := [edition._replace(is_named=False) for edition in listed if not edition.title]:
            return unknown
    return by_imprint(item, pages)
