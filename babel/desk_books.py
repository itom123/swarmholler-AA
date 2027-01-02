from __future__ import annotations

import contextlib
import json
import re
import sqlite3
from collections.abc import Iterable
from pathlib import Path
from typing import Any, NamedTuple

import beyond
import book_pages
import printed_numbers
import reading_shelf

READ = ("pdf", "epub", "txt")
MOST_LETTERS = 12_000
MOST_PAGES = 6
MOST_FACTS = 8
MOST_MARKS = 60
DAMAGED = reading_shelf.DAMAGED
WRITTEN_BY_HAND = frozenset(("pen", "pencil", "strip", "eraser"))
HYPHEN = re.compile(r"(\w)[-\u00ad\u00ac] (?=[^\W\d_A-Z])")


FETCHED = "SELECT item_id FROM arrivals WHERE user_id=:user AND state='ready' UNION SELECT item_id FROM orders WHERE user_id=:user AND item_id IS NOT NULL"


DEEP, DEPTH_SECONDS = 4, 0.3


class Missing(Exception):
    pass


class Kept(NamedTuple):
    row: sqlite3.Row
    sha256: str
    extension: str

    @property
    def place(self) -> str:
        return "page" if self.extension == "pdf" else "chapter"


def books(conn: sqlite3.Connection, user, name: str | None = None) -> dict[str, Kept]:
    rows = conn.execute(
        f"SELECT i.*, f.sha256, lower(f.extension) AS extension, f.page_count FROM {reading_shelf.STORED} WHERE {reading_shelf.VISIBLE} AND lower(f.extension) IN {READ}"
        f"{' AND i.id=:name' if name else ''} ORDER BY {reading_shelf.OWN_FIRST}", {"user": user["id"], "admin": False, "name": name}).fetchall()
    fetched = {row[0] for row in conn.execute(FETCHED, {"user": user["id"]})}
    found: dict[str, Kept] = {}
    for row in rows:
        if row["id"] not in found and (row["id"] in fetched or beyond.is_published(row)):
            found[row["id"]] = Kept(row, row["sha256"], row["extension"])
    return found


def book(conn: sqlite3.Connection, user, name: Any) -> Kept:
    found = books(conn, user, name).get(name) if isinstance(name, str) and name else None
    if not found:
        raise Missing("There is no book with this id. find_books gives the ids.")
    return found


def card(kept: Kept) -> dict[str, Any]:
    row = kept.row
    return {"book": row["id"], "title": row["title"], "author": ", ".join(beyond.authors_of(row)), **({"year": row["year"]} if row["year"] else {})}


def beginnings(words: str) -> list[str]:
    return [term.rstrip("*") for term in book_pages.terms_of(words)]


def by_name(found: Iterable[Kept], words: str, author: str) -> list[Kept]:
    wanted, writers = beginnings(words), beginnings(author)
    ranked = []
    for kept in found:
        title = book_pages.fold(" ".join(filter(None, (kept.row["title"], kept.row["subtitle"]))))
        people = book_pages.fold(" ".join(beyond.authors_of(kept.row)))
        if all(word in title or word in people for word in wanted) and all(word in people for word in writers):
            ranked.append((sum(word not in title for word in wanted), len(title), kept))
    return [kept for *_, kept in sorted(ranked, key=lambda one: one[:2])]


def reading(conn: sqlite3.Connection, user_id: int) -> dict[str, sqlite3.Row]:
    return {row["sha256"]: row for row in conn.execute("SELECT sha256, book, marks, updated_at FROM reading_shelf WHERE user_id=? AND form='book' AND removed=0", (user_id,))}


def share_read(row: sqlite3.Row | None) -> float | None:
    if not row:
        return None
    said = json.loads(row["book"])
    pages, spread = said.get("turned") or said.get("pages") or 0, said.get("spread")
    return round(min(1.0, (2 * spread + 1) / pages), 3) if pages and isinstance(spread, (int, float)) and spread >= 0 else None


def whole_page(parts: list[str]) -> str:
    text = ""
    for part in parts:
        shared = next((size for size in range(min(len(text), len(part), book_pages.TAIL), 0, -1) if text.endswith(part[:size])), 0)
        text = f"{text} {part[shared:].lstrip()}".strip() if shared == 0 else text + part[shared:]
    return text


def read_to(rows: Iterable[sqlite3.Row], count: int) -> tuple[dict[int, list[str]], str]:
    texts: dict[int, list[str]] = {}
    for row in rows:
        if row["number"] not in texts and len(texts) == count:
            return texts, book_pages.text_of(row)
        texts.setdefault(row["number"], []).append(book_pages.text_of(row))
    return texts, ""


def printed_on(index: sqlite3.Connection, kept: Kept, numbers: Iterable[int]) -> dict[int, dict[str, int]]:
    return {page: {"printed_page": number} for page, number in printed_numbers.printed(index, kept.sha256, numbers).items()} if kept.extension == "pdf" else {}


def pages(data: Path, kept: Kept, first: int, count: int, skip: int, most: int) -> dict[str, Any]:
    with contextlib.closing(book_pages.connect(data, True)) as index:
        rows = index.execute("SELECT p.number, p.text FROM pages p JOIN books b ON b.key=p.book WHERE b.sha256=? AND p.number>=? ORDER BY p.key", (kept.sha256, first))
        texts, next_text = read_to(rows, count)
        last = index.execute("SELECT max(p.number) FROM pages p JOIN books b ON b.key=p.book WHERE b.sha256=?", (kept.sha256,)).fetchone()[0]
        printed = printed_on(index, kept, texts)
    if last is None:
        raise Missing("The words of this book are not in the index yet, or its pages are pictures without words.")
    numbers = sorted(texts)
    following = [texts[number][0] for number in numbers[1:]] + [next_text]
    found, left = [], most
    for number, after in zip(numbers, following):
        text = without_the_next(whole_page(texts[number]), after)
        part = book_pages.whole_words(text[skip:], left)
        if not part:
            break
        end = skip + len(part)
        found.append({kept.place: number, **printed.get(number, {}), "text": part.strip(), **({"more": end} if end < len(text) else {})})
        left -= len(part)
        if end < len(text) or left < 200:
            break
        skip = 0
    return {"last": last, "pages": found}


def without_the_next(text: str, after: str) -> str:
    shared = next((size for size in range(min(len(text) - 1, len(after), book_pages.TAIL), 11, -1) if text.endswith(after[:size])), 0)
    return text[:len(text) - shared].rstrip()


def names(items: list[dict[str, Any]], wanted: str, share: float, most: int) -> list[dict[str, Any]]:
    asked = book_pages.fold(wanted).strip()
    found = []
    for one in items:
        if one["first"] > share or asked and not any(asked in book_pages.fold(form) for form in (one["name"], *one["also"])):
            continue
        facts = [{"says": fact["text"], "line": fact["quote"], "at": round(fact["at"], 3)} for fact in one["facts"] if fact["at"] <= share][:MOST_FACTS if asked else 0]
        found.append({"name": one["name"], "kind": one["kind"], "is": one["is"], "mentions": one["count"], **({"also": one["also"]} if one["also"] else {}), **({"facts": facts} if facts else {})})
    return sorted(found, key=lambda one: -one["mentions"])[:most]


class Spot(NamedTuple):
    top: float
    bottom: float
    left: float
    words: str
    colour: str


def spot_of(stroke: dict[str, Any], aspect: float) -> Spot | None:
    points, words = stroke.get("pts") or [], stroke.get("t")
    if stroke.get("tool") in WRITTEN_BY_HAND or not isinstance(words, str) or not words.strip() or len(points) < 4:
        return None
    reach = float(stroke.get("w") or 0) / 2 * aspect
    return Spot(min(points[1::2]) - reach, max(points[1::2]) + reach, min(points[::2]), words.strip(), str(stroke.get("c")))


def passages(strokes: list[dict[str, Any]], aspect: float) -> list[str]:
    spots = sorted(filter(None, (spot_of(stroke, aspect) for stroke in strokes)), key=lambda one: (one.top, one.left))
    found: list[list[Spot]] = []
    for spot in spots:
        near = next((group for group in reversed(found) if group[-1].colour == spot.colour and spot.top - group[-1].bottom < 0.45 * (spot.bottom - spot.top)), None)
        near.append(spot) if near else found.append([spot])
    return [HYPHEN.sub(r"\1", " ".join(spot.words for spot in group)) for group in found]


def depths(data: Path, named: dict[str, Kept], wordings: list[str]) -> dict[str, int]:
    found: dict[str, int] = {}
    with contextlib.closing(book_pages.connect(data, True)) as index:
        book_pages.in_time(index, DEPTH_SECONDS)
        search = book_pages.Search(index, named)
        with contextlib.suppress(sqlite3.OperationalError):
            for wording in wordings:
                if not book_pages.is_line(wording):
                    found[wording] = search.depth(wording)
    return found


def marks(found: Iterable[Kept], read: dict[str, sqlite3.Row], words: str, most: int) -> list[dict[str, Any]]:
    asked = beginnings(words)
    marked = []
    for kept in found:
        row = read.get(kept.sha256)
        if not row or not row["marks"]:
            continue
        try:
            said, leaves = json.loads(row["book"]), reading_shelf._pages(row["marks"])
        except DAMAGED:
            continue
        aspect = float(said.get("aspect") or 0.7)
        count = said.get("turned") or said.get("pages") or 0
        for page, strokes in sorted(leaves.items(), key=lambda leaf: int(leaf[0])):
            number = count + 1 - int(page) if said.get("rtl") and count else int(page)
            for passage in passages(strokes, aspect):
                if all(word in book_pages.fold(passage) for word in asked):
                    place = {"page": number} if kept.extension == "pdf" else {"at": round(number / count, 3)} if count else {}
                    marked.append((row["updated_at"], {**card(kept), **place, "line": passage}))
    return [one for _, one in sorted(marked, key=lambda one: one[0], reverse=True)[:most]]


def proof(data: Path, kept: Kept, line: str) -> dict[str, Any] | None:
    if not book_pages.is_made(data):
        return None
    with contextlib.closing(book_pages.connect(data, True)) as index:
        book_pages.in_time(index, book_pages.SECONDS)
        search = book_pages.Search(index, [kept.sha256])
        said = " ".join(line.split())[:book_pages.LONGEST_QUERY]
        try:
            found = search.exactly(said) if book_pages.terms_of(said) else []
            found = found or (search.with_line(said) if book_pages.is_sentence(said) else [])
            printed = printed_on(index, kept, [found[0].number]).get(found[0].number, {}) if found else {}
        except sqlite3.OperationalError:
            return None
    return {**book_pages.told(found[0], kept.row["id"], kept.extension), **printed} if found else None
