from __future__ import annotations

import contextlib
import functools
import math
import re
import sqlite3
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from typing import Any, NamedTuple

import httpx

import beyond
import book_pages
import catalogue
import doors
import published
import scholarly_lookup
from book_pages import SENTENCE, UNIT, Search
from plain_title import plain
from scry_lines import COMMON, Line, Unfit, names

PARTS = ("words", "editions")
MOST_BODY = 4000
ZONES = ((0.18, 0.42), (0.58, 0.85), (0.42, 0.58))
AT_ONCE = 2
LOOKED_AT, MOST_LOOKED_AT, ENOUGH = 6, 60, 8
SIZES = {False: (11, 30), True: (16, 60)}
RARE, MOST_NAMES, MOST_RARE = 2, 2, 5
USUAL, MANY = ("with", "und", "dans"), 2000
SURE = 0.85
MOST_EDITIONS = 24
FRONT, BACK, TITLE_PAGES = 14, 6, 4
SPARE_SHARE = 0.06
CLEAN = re.compile(r"[^\d:;()\[\]{}<>|/\\*_=+~^%$#@\u00a7\u2026\u00b1\u00b7\u0000-\u001f\u007f-\u009f\ufff0-\uffff]+")
STARTS = re.compile(r"[^\W\d_a-z]")
SHOUTED = re.compile(r"[^\W\d_a-z]{3,}")
COLON = re.compile(r"\s*:\s+|\s*\uff1a\s*")
EASTERN = re.compile(rf"[{book_pages.FAR_EAST}\u00b7\u30fb]{{2,}}")
WRITTEN_BY = re.compile(r"(?i)^\s*by\s+|\s*[\[(].*$")
DAMAGED = re.compile(r"\b\w{1,3}\.$|\s[.,]|\.\s*\.|[a-z][A-Z]|\b[a-z]\W[A-Z]\w")
IMPRINT = re.compile(r"(?i)\bisbn\b|copyright|\u00a9|\bpublished\b|\bprinted\b|\bverlag\b|\bd\u00e9p\u00f4t l\u00e9gal\b|\u51fa\u7248|\u7248\u6b21|\u5370\u5237|\u5370\u6b21|\u767c\u884c|\u53d1\u884c|\ud3b4\ub0b8|\ubc1c\ud589")
HOUSE_TAIL = re.compile(r"\b(?:inc|ltd|llc|limited|co|company|publishers?|publishing|publications?|verlag|group|books|editions?)\b")


class Told(NamedTuple):
    number: int
    text: str


class Source(NamedTuple):
    title: str
    author: str
    share: float
    copies: int
    row: dict[str, Any]


class Agreed(NamedTuple):
    title: str
    subtitle: str
    authors: tuple[str, ...]
    places: list[int]
    row: dict[str, Any]


class Known(NamedTuple):
    language: str = ""
    year: int | None = None
    publisher: str | None = None


class Front(NamedTuple):
    isbns: frozenset[str]
    text: str
    folded: str
    pages: int


def sentences(text: str) -> list[str]:
    cuts = [0, *(found.end() for found in SENTENCE.finditer(text)), len(text)]
    return [text[first:last].strip() for first, last in zip(cuts, cuts[1:])][1:-1]


def weight(text: str, count: Callable[[str], int], least_seen: int = RARE) -> float:
    words = UNIT.findall(text)
    has_cases = any(mark.islower() for mark in text)
    least, most = SIZES[not has_cases]
    if not least <= len(words) <= most or not CLEAN.fullmatch(text) or has_cases and (not STARTS.match(text) or SHOUTED.search(text) or DAMAGED.search(text)):
        return 0
    try:
        line = Line(text, count)
    except Unfit:
        return 0
    if line.wide:
        return 1 + len(words) / SIZES[True][1]
    seen = [count(word) for word in {word.lower() for word in words} if len(word) > 3 and word.lower() not in COMMON]
    if any(pages < least_seen for pages in seen) or sum(word[:1].isupper() for word in words[1:]) > MOST_NAMES:
        return 0
    return sum(1 / math.log(2 + pages) for pages in sorted(seen)[:MOST_RARE])


def telling(pages: list[tuple[int, str]], count: Callable[[str], int]) -> list[Told]:
    found: list[Told] = []
    least_seen = RARE if max(map(count, USUAL)) >= MANY else 0
    for first, last in ZONES:
        start = math.floor(first * len(pages))
        here = pages[start:max(math.ceil(last * len(pages)), start + 1)]
        stride = max(1, round(len(here) / LOOKED_AT))
        fitting: list[tuple[float, int, str]] = []
        for number, text in [page for at in range(stride) for page in here[at::stride]][:MOST_LOOKED_AT]:
            fitting += [(value, number, said) for said in sentences(text) if (value := weight(said, count, least_seen)) and said not in [one.text for one in found]]
            if len(fitting) >= ENOUGH:
                break
        if fitting:
            _, number, said = max(fitting, key=lambda one: one[0])
            found.append(Told(number, said))
    return found


def is_one_work(one: Source, other: Source) -> bool:
    if not doors.is_titled(doors.names_of_title(one.title), doors.names_of_title(other.title)) and not doors.is_titled(doors.names_of_title(other.title), doors.names_of_title(one.title)):
        return False
    ours, theirs = names(one.author), names(other.author)
    return not ours or not theirs or bool(ours & theirs)


def agreed(finds: list[list[Source]]) -> Agreed | None:
    sure = [[one for one in found if one.share >= SURE] for found in finds]
    best = None
    for first in range(len(sure)):
        for second in range(first + 1, len(sure)):
            for one, other in product(sure[first], sure[second]):
                if is_one_work(one, other):
                    weight_of = (one.copies + other.copies, one.share + other.share)
                    if best is None or weight_of > best[0]:
                        best = (weight_of, one, other, [first, second])
    if not best:
        return None
    _, one, other, places = best
    alike = [source for found in sure for source in found if is_one_work(source, one)]
    titles: Counter[str] = Counter()
    subtitles: Counter[str] = Counter()
    for source in alike:
        title, _, subtitle = (part.strip() for part in COLON.sub(": ", bare(source.title), count=1).partition(": "))
        titles[title] += source.copies
        subtitles[subtitle] += source.copies
    subtitle, count = subtitles.most_common(1)[0]
    return Agreed(max(titles, key=lambda title: (titles[title], -len(title))), subtitle if 2 * count > subtitles.total() else "", credited(alike), places, one.row)


def bare(title: str) -> str:
    return " ".join(doors.BRACKETS.sub(" ", title).split()) or title


def people(part: str) -> list[str]:
    pieces = [piece.strip() for piece in part.split(",") if piece.strip()]
    sizes = [len(piece.split()) for piece in pieces]
    if len(pieces) < 2:
        return pieces
    if len(pieces) % 2 == 0 and all(size == 1 for size in sizes[::2]) or len(pieces) == 2 and sizes[1] == 1:
        return [f"{first} {last}" for last, first in zip(pieces[::2], pieces[1::2])]
    return pieces


def names_in(author: str) -> list[str]:
    parts = re.split(r"\s*[;&]\s*|\s+and\s+", WRITTEN_BY.sub("", doors.BRACKETS.sub(" ", author)))
    return [" ".join(EASTERN.findall(name)) or name for part in parts for name in people(part)]


def credited(sources: list[Source]) -> tuple[str, ...]:
    votes: Counter[str] = Counter()
    forms: dict[str, Counter[str]] = {}
    for source in sources:
        for name in names_in(source.author):
            family = doors.family_of(name)
            votes[family] += source.copies
            forms.setdefault(family, Counter())[name] += source.copies
    half = sum(source.copies for source in sources if source.author) / 2
    return tuple(forms[family].most_common(1)[0][0] for family, count in votes.items() if family and count >= half)

def near(conn: sqlite3.Connection, user, index: Search, told: list[Told], books: dict[str, tuple[str, str]]) -> Agreed | None:
    finds = []
    for one in told:
        found = []
        for hit in index.with_line(one.text):
            item = conn.execute("SELECT * FROM items WHERE id=?", (books[hit.sha256][0],)).fetchone()
            if item and item["title"] and beyond.authors_of(item):
                share = len(hit.line["hit"]) / max(1, len(one.text))
                found.append(Source(item["title"], "; ".join(beyond.authors_of(item)), min(1.0, share), 1, {"item": item["id"]}))
        finds.append(found)
    return agreed(finds)


def far(context, conn: sqlite3.Connection, user, told: list[Told], has_papers: bool) -> Agreed | None:
    finds: list[list[Source]] = []
    trouble = None
    for group in (told[:AT_ONCE], told[AT_ONCE:]):
        if not group or finds and not any(finds):
            break
        for rows in beyond.find_each(context, conn, user, "quotes", [{"text": one.text, "papers": has_papers} for one in group]):
            if isinstance(rows, Exception):
                trouble, rows = rows, []
            finds.append([Source(*named(row), row["line"]["share"], int(row.get("copies") or 1), row) for row in rows if row.get("line")])
        if found := agreed(finds):
            return found
    if trouble:
        raise trouble
    return None


def named(row: dict[str, Any]) -> tuple[str, str]:
    author = str(row.get("author") or "")
    return plain(str(row.get("title") or ""), [author] if author else [])[0], author


def front_of(pages: list[tuple[int, str]], count: int | None) -> Front:
    last = max((number for number, _ in pages), default=0)
    ends = [(number, text) for number, text in pages if number <= FRONT or number > last - BACK]
    imprint = " ".join(text for number, text in ends if number <= TITLE_PAGES or IMPRINT.search(text))
    return Front(frozenset(map(long_isbn, catalogue.printed_isbns(" ".join(text for _, text in ends)))), imprint, f" {catalogue.folded(imprint)} ", count or last)


def long_isbn(isbn: str) -> str:
    if len(isbn) != 10:
        return isbn
    body = "978" + isbn[:9]
    return body + str(-sum(int(digit) * (3 if at % 2 else 1) for at, digit in enumerate(body)) % 10)


def is_house_printed(house: str, front: Front) -> bool:
    said = catalogue.folded(house)
    short = " ".join(HOUSE_TAIL.sub(" ", said).split())
    return any(len(name) > 2 and f" {name} " in front.folded or len(name) > 1 and not name.isascii() and name in front.folded for name in (said, short))


def proof_of(edition: dict[str, Any], front: Front) -> list[str]:
    return [field for field, is_printed in (
        ("isbn", bool(edition["isbn"]) and long_isbn(edition["isbn"]) in front.isbns),
        ("publisher", bool(edition["publisher"]) and is_house_printed(edition["publisher"], front)),
        ("year", bool(edition["year"]) and catalogue.year_is_printed(edition["year"], front.text))) if is_printed]


def has_pages(edition: dict[str, Any], front: Front) -> bool:
    return bool(edition.get("pages") and front.pages) and abs(edition["pages"] - front.pages) <= max(4, SPARE_SHARE * front.pages)


def agreement(edition: dict[str, Any], known: Known) -> int:
    return int(bool(known.year) and edition["year"] == known.year) + int(bool(known.publisher and edition["publisher"]) and catalogue.same_house(known.publisher, edition["publisher"]))


def value_of(edition: dict[str, Any], front: Front, known: Known) -> tuple:
    proof = edition["proof"]
    return (
        "isbn" in proof, len(proof) + agreement(edition, known), edition["language"] in (None, known.language) or not known.language, has_pages(edition, front), bool(edition["isbn"]) + bool(edition["publisher"]) + bool(edition["year"]), -(edition["year"] or 9999))


def asked_catalogues(title: str, authors: list[str], isbns: frozenset[str]) -> list[dict[str, Any]]:
    jobs = [lambda: catalogue.by_title(title, authors), lambda: catalogue.congress(title, authors), *(functools.partial(catalogue.by_isbn, isbn) for isbn in sorted(isbns)[:3])]
    found, silent = [], 0
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        for answer in [pool.submit(job) for job in jobs]:
            try:
                found += answer.result()
            except (catalogue.Unreachable, httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
                silent += 1
    if silent == len(jobs):
        raise catalogue.Unreachable("catalogues")
    return found


def merged(editions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    for edition in editions:
        isbn = long_isbn(edition["isbn"]) if edition["isbn"] else None
        twin = next((one for one in kept if isbn and one["isbn"] == isbn or one["year"] == edition["year"] and (not isbn or not one["isbn"]) and one["publisher"] and edition["publisher"] and catalogue.same_house(one["publisher"], edition["publisher"])), None)
        if twin:
            twin.update({field: value for field, value in edition.items() if value and not twin.get(field)})
            twin["isbn"] = twin["isbn"] and long_isbn(twin["isbn"])
        elif edition["year"] or edition["publisher"] or isbn:
            kept.append({**edition, "isbn": isbn})
    return kept


def editions(title: str, authors: list[str], front: Front, known: Known) -> list[dict[str, Any]]:
    wanted = {"title": title, "authors": authors}
    fitting = [one for one in asked_catalogues(title, authors, front.isbns) if catalogue.same_work(wanted, one) or doors.is_titled(doors.names_of_title(one["title"]), doors.names_of_title(title)) and bool(catalogue.surnames(authors) & catalogue.surnames(one["authors"]))]
    told = [{**one, "proof": proof_of(one, front)} for one in merged(fitting)]
    return sorted(told, key=lambda one: value_of(one, front, known), reverse=True)[:MOST_EDITIONS]


def article_of(doi: str) -> dict[str, Any] | None:
    with contextlib.suppress(catalogue.Unreachable):
        registered = scholarly_lookup._registered_article(doi)
        if registered:
            return scholarly_lookup.merge_crossref({"title": None, "subtitle": None, "authors": [], "confidence": {}, "warnings": []}, registered)
    return None


def may_leave(item: sqlite3.Row) -> bool:
    return beyond.is_published(item) or item["kind"] == "book" and not published.is_known_thesis(item)


def pages_of(index: sqlite3.Connection, sha256: str) -> list[tuple[int, str]]:
    return [(row["number"], book_pages.text_of(row)) for row in index.execute("SELECT p.number, p.text FROM pages p JOIN books b ON b.key=p.book WHERE b.sha256=? ORDER BY p.key", (sha256,))]


def is_read(index: sqlite3.Connection, sha256: str) -> bool:
    return index.execute("SELECT 1 FROM books WHERE sha256=?", (sha256,)).fetchone() is not None


def shown(told: list[Told], places: list[int], extension: str) -> list[dict[str, Any]]:
    return [{"page" if extension == "pdf" else "chapter": told[place].number, "text": told[place].text} for place in sorted(places, key=lambda place: told[place].number)]


def words(context, conn: sqlite3.Connection, user, item: sqlite3.Row, file: sqlite3.Row) -> dict[str, Any]:
    extension = file["extension"].lower()
    if not book_pages.is_made(context.DATA_DIR):
        return {"state": "unread"}
    with contextlib.closing(book_pages.connect(context.DATA_DIR, True)) as index:
        pages = pages_of(index, file["sha256"])
        books = {sha256: book for sha256, book in book_pages.books_of(conn, user).items() if sha256 != file["sha256"]}
        search = Search(index, books)
        told = telling(pages, functools.lru_cache(maxsize=None)(search.count))
        if len(told) < AT_ONCE:
            return {"state": "silent" if pages or is_read(index, file["sha256"]) else "unread"}
        found = near(conn, user, search, told, books)
    conn.rollback()
    is_near = bool(found)
    if not found:
        if not may_leave(item):
            raise context.ApiError(403, "private_paper", "The words of a private paper stay here.")
        found = far(context, conn, user, told, item["kind"] != "book")
    if not found:
        return {"state": "unknown"}
    row = found.row
    work = {"title": found.title, "subtitle": found.subtitle, "authors": list(found.authors), "kind": "journal" if row.get("family") == "journals" else "book", "item": row.get("item"), "isNear": is_near}
    if work["kind"] == "journal" and row.get("doi"):
        work["article"] = article_of(row["doi"])
    return {"state": "known", "work": work, "lines": shown(told, found.places, extension)}


def handle(handler, conn: sqlite3.Connection, user, method: str, context) -> None:
    if method != "POST":
        raise context.ApiError(405, "not_allowed", "Use POST.")
    if handler.headers.get("X-Library-Account") != str(user["id"]):
        raise context.ApiError(403, "other_account", "This book belongs to another account.")
    said = handler.read_json(MOST_BODY)
    name, part, title, authors = said.get("item"), said.get("part"), beyond.tidy(said.get("title"), 300), said.get("authors", [])
    if not isinstance(name, str) or part not in PARTS or not isinstance(authors, list) or part == "editions" and not title:
        raise context.ApiError(400, "invalid_request", "This request is not valid.")
    item = conn.execute("SELECT * FROM items WHERE id=? AND deleted_at IS NULL", (name,)).fetchone()
    if not item or item["owner_id"] != user["id"] and user["role"] != "admin" and item["visibility"] != "public":
        raise context.ApiError(404, "no_item", "This book is not in the library.")
    file = conn.execute("SELECT * FROM item_files WHERE item_id=?", (item["id"],)).fetchone()
    if not file:
        raise context.ApiError(404, "no_item", "This book is not in the library.")
    if part == "words":
        handler.send_json(200, words(context, conn, user, item, file))
        return
    pages = []
    if book_pages.is_made(context.DATA_DIR):
        with contextlib.closing(book_pages.connect(context.DATA_DIR, True)) as index:
            pages = pages_of(index, file["sha256"])
    conn.rollback()
    try:
        found = editions(title, [beyond.tidy(str(one), 120) for one in authors[:beyond.MOST_AUTHORS] if str(one).strip()], front_of(pages, file["page_count"]), Known((item["language"] or "").split("-")[0], item["year"], item["publisher"]))
    except catalogue.Unreachable:
        raise context.ApiError(502, "no_answer", "The library catalogues are not answering right now.") from None
    handler.send_json(200, {"editions": found})
