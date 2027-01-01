from __future__ import annotations

import contextlib
import json
import re
import sqlite3
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, NamedTuple

import beyond
import reading_shelf
from translator import LANGUAGES

DATABASE = "doors.sqlite3"
SCHEMA = "CREATE TABLE IF NOT EXISTS searches (name TEXT PRIMARY KEY, rows TEXT NOT NULL, asked_at REAL NOT NULL)"
SECONDS = 60
AGAIN_SECONDS = 30 * 24 * 3600
MOST_BODY = 2000
TITLES = ""
TOO_WIDE = 400
MOST_ROWS, MOST_BOOKS = 3, 12
LEAST_COMMON = 3
TELLING_WORDS, TELLING_SIGNS = 3, 5
MORE_WORDS, MORE_SIGNS = 3, 5
MOST_ASKED = 2
HEAVY = 120_000_000
ITEM = re.compile(r"[0-9a-f]{8}")
EAST = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
BRACKETS = re.compile(r"[(\[{\u3010\u3014\uff08\uff3b][^)\]}\u3011\u3015\uff09\uff3d]*[)\]}\u3011\u3015\uff09\uff3d]")
TAIL = re.compile(r"\s*(?:[:;/=|\uff1a\uff1b\uff0f]|\s[-\u2013\u2014]\s|\u2014\u2014|\s*[(\[\u3010\u3014\uff08]).*$", re.S)
VOLUME = re.compile(r"[\s,.]*\b(?:vol(?:ume|\.)?|band|bd\.?|tome|tomo|part|book)\s*\.?\s*(?:\d+|[ivxl]+|one|two|three|four|five|six|seven|eight|nine|ten)\b.*$|[\s,]*[\u7b2c]?[\d\u4e00-\u5341\u4e0a\u4e0b\u4e2d]+[\u5377\u518c\u90e8].*$", re.I)
ARTICLE = re.compile(r"^(?:the|a|an|le|la|les|l|un|une|der|die|das|ein|eine|el|los|las|il|lo|gli|o|os)\s+")
PLAIN = re.compile(r"[^\w]+|_")
CUTS = re.compile(r"[\s\u00b7\u30fb\u2022.\uff0e]+")
UNTIDY = re.compile(r"[\[\]|@]|\d{4}|\.(?:com|org|net)\b|&&")
ROLE = re.compile(r"[\u8457\u7f16\u8bd1\u8b6f\u7de8]+$")
WROTE = re.compile(r"auth?or|writ|wrote|auteur|[e\u00e9]crit|autor|verfass|geschrieb|scritt|escrit|\u0430\u0432\u0442\u043e\u0440|\u043d\u0430\u043f\u0438\u0441|\u8457|\u4f5c\u8005|\u4f5c\u5bb6|\u64b0|\uc800\uc790|\uc791\uac00|\uc9c0\uc740", re.I)
PIECE = re.compile(r"^(?:chapter|part|appendix|section|act|scene|figure|table|lecture|note)\b|^\u7b2c?[\d\u4e00-\u5341\u767e]+[\u7ae0\u8282\u90e8\u56de]", re.I)
ALONE = {"plato", "aristotle", "homer", "virgil", "ovid", "euclid", "sophocles", "euripides", "aeschylus", "herodotus", "plutarch", "seneca", "cicero", "horace", "voltaire", "moliere", "stendhal", "novalis", "spinoza", "epictetus", "lucretius"}
AFTER = {"jr", "sr", "ii", "iii", "iv", "phd", "md"}
EVERYBODYS = {
    "collected works", "complete works", "works", "selected works", "selected writings", "collected writings", "writings", "letters", "collected letters", "correspondence", "diary", "diaries", "journal", "journals", "poems", "collected poems", "selected poems",
    "essays", "collected essays", "notebooks", "notebook", "memoirs", "autobiography", "plays", "stories", "short stories", "speeches", "lectures", "manuscripts", "introduction", "preface", "appendix", "bible", "readme",
    "\u5168\u96c6", "\u6587\u96c6", "\u65e5\u8bb0", "\u4e66\u4fe1", "\u4e66\u4fe1\u96c6", "\u9009\u96c6", "\u8bd7\u96c6", "\u5e8f\u8a00", "\u9644\u5f55", "\u56de\u5fc6\u5f55", "\u81ea\u4f20"}
FORMATS = {"epub": 4, "pdf": 3, "azw3": 2, "mobi": 2, "azw": 2, "fb2": 1, "djvu": 1, "txt": 1}
CODES = {
    "english": "en", "chinese": "zh", "german": "de", "french": "fr", "spanish": "es", "italian": "it", "russian": "ru", "japanese": "ja", "korean": "ko", "portuguese": "pt", "dutch": "nl", "polish": "pl", "latin": "la", "greek": "el"}

_lock = threading.Lock()
_shelves: dict[int, tuple[tuple, Shelf]] = {}


class Work(NamedTuple):
    titles: tuple[str, ...]
    authors: tuple[str, ...]
    said: str
    language: str


class Book(NamedTuple):
    item: str
    title: str
    authors: tuple[str, ...]


def fold(text: str) -> str:
    return "".join(mark for mark in unicodedata.normalize("NFKD", text).casefold() if not unicodedata.combining(mark))


def squeeze(text: str) -> str:
    plain = " ".join(PLAIN.sub(" ", fold(text)).split())
    plain = ARTICLE.sub("", plain) or plain
    return plain.replace(" ", "") if EAST.search(plain) else plain


def names_of_title(title: str) -> set[str]:
    bare = BRACKETS.sub(" ", title)
    short = TAIL.sub("", title)
    return {name for name in map(squeeze, (bare, short, VOLUME.sub("", short), VOLUME.sub("", bare))) if name}


def is_telling(name: str) -> bool:
    return len(name) >= TELLING_SIGNS if EAST.search(name) else len(name.split()) >= TELLING_WORDS


def is_longer(title: str, name: str) -> bool:
    if EAST.search(name):
        return name in title and len(title) - len(name) <= MORE_SIGNS
    return f" {name} " in f" {title} " and len(title.split()) - len(name.split()) <= MORE_WORDS


def is_titled(titles: set[str], names: set[str]) -> bool:
    return bool(titles & names) or any(is_longer(title, name) for name in names if is_telling(name) for title in titles)


def tokens_of(name: str) -> list[str]:
    bare = ROLE.sub("", fold(BRACKETS.sub(" ", name)).strip()).strip()
    if "," in bare:
        last, first = bare.split(",", 1)
        bare = f"{first} {last}"
    return [token for part in CUTS.split(bare) if (token := PLAIN.sub("", part)) and token not in AFTER]


def family_of(name: str) -> str:
    return (tokens_of(name) or [""])[-1]


def is_in(family: str, text: str) -> bool:
    if len(family) < 2:
        return False
    return family in text if EAST.search(family) else family in PLAIN.sub(" ", text).split()


def is_by(work: Work, authors: Iterable[str]) -> bool:
    authors = [name for name in authors if name.strip()]
    written, said = fold(" ".join(authors)), fold(work.said)
    return any(is_in(family_of(name), written) for name in work.authors) or any(len(family) > 2 or EAST.search(family) for family in map(family_of, authors) if is_in(family, said))


def is_same(one: str, other: str) -> bool:
    first, second = tokens_of(one), tokens_of(other)
    if not first or not second or first[-1] != second[-1]:
        return False
    if EAST.search(first[-1]):
        return True
    if 1 in (len(first), len(second)):
        return len(first) == len(second) and first[0] in ALONE
    return first[0][0] == second[0][0] and (first[0] == second[0] or 1 in (len(first[0]), len(second[0])))


class Shelf:
    def __init__(self, books: Iterable[Book]):
        self.by_title: dict[str, list[Book]] = defaultdict(list)
        self.by_family: dict[str, list[tuple[str, Book]]] = defaultdict(list)
        for book in books:
            for name in names_of_title(book.title):
                self.by_title[name].append(book)
            for author in book.authors:
                self.by_family[family_of(author)].append((author, book))

    def work(self, work: Work, without: set[str] = frozenset()) -> list[str]:
        names = set().union(*(names_of_title(title) for title in work.titles))
        exact = [book for name in sorted(names, key=len, reverse=True) for book in self.by_title.get(name, ())]
        telling = [name for name in names if is_telling(name)]
        longer = [book for title, books in self.by_title.items() if any(is_longer(title, name) for name in telling) for book in books] if telling else []
        return list(dict.fromkeys(book.item for book in (*exact, *longer) if book.item not in without and is_by(work, book.authors)))[:MOST_BOOKS]

    def by(self, names: Iterable[str], without: set[str] = frozenset()) -> list[str]:
        found = [book for name in names for author, book in self.by_family.get(family_of(name), ()) if is_same(name, author)]
        return list(dict.fromkeys(book.item for book in found if book.item not in without))[:MOST_BOOKS]


def shelf_of(conn: sqlite3.Connection, user) -> Shelf:
    sign = tuple(conn.execute("SELECT count(*), max(updated_at), sum(deleted_at IS NULL), sum(visibility='public') FROM items").fetchone())
    with _lock:
        known = _shelves.get(user["id"])
    if known and known[0] == sign:
        return known[1]
    rows = conn.execute(
        f"SELECT DISTINCT i.id, i.title, i.authors FROM {reading_shelf.STORED} WHERE {reading_shelf.VISIBLE} AND i.title<>'' ORDER BY {reading_shelf.OWN_FIRST}", {"user": user["id"], "admin": False}).fetchall()
    shelf = Shelf(Book(row["id"], row["title"], tuple(beyond.authors_of(row))) for row in rows)
    with _lock:
        _shelves[user["id"]] = (sign, shelf)
    return shelf


def forms_of(item: dict[str, Any], carried: dict[str, Any] | None = None) -> list[str]:
    if carried:
        return [name for name in (carried.get("name"), *(pair[-1] if isinstance(pair, list) else pair for pair in carried.get("also") or ())) if isinstance(name, str) and name]
    return [name for name in (item["name"], *item.get("also", ())) if name]


def writers_of(item: dict[str, Any], people: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    tied = [people[one[0]] for one in item.get("with", ()) if one[0] in people and WROTE.search(one[1] or "")]
    said = fold(item.get("is") or "")
    return tied or sorted((one for one in people.values() if is_in(family_of(one["name"]), said)), key=lambda one: said.index(family_of(one["name"])))


def works_of(items: list[dict[str, Any]], names: dict[str, dict[str, Any]], own: str, to: str | None) -> dict[str, list[Work]]:
    people = {one["id"]: one for one in items if one["kind"] == "person"}
    found = {}
    for item in items:
        if item["kind"] != "work":
            continue
        writers = writers_of(item, people)
        printed = Work(tuple(forms_of(item)), tuple(name for one in writers for name in forms_of(one)), item.get("is") or "", own)
        carried = names.get(item["id"]) if to else None
        said = [Work(tuple(forms_of(item, carried)), tuple(name for one in writers if (also := names.get(one["id"])) for name in forms_of(one, also)), carried.get("is") or "", to)] if carried else []
        found[item["id"]] = [*said, printed]
    return found


def authors_in(items: list[dict[str, Any]], names: dict[str, dict[str, Any]], to: str | None) -> dict[str, list[str]]:
    people = {one["id"]: one for one in items if one["kind"] == "person"}
    writers = {one["id"] for item in items if item["kind"] == "work" for one in writers_of(item, people)}
    return {key: [*forms_of(people[key]), *(forms_of(people[key], names[key]) if to and key in names else ())] for key in writers}


def is_askable(work: Work) -> bool:
    title = squeeze(work.titles[0]) if work.titles else ""
    return bool(work.authors) and not PIECE.search(work.titles[0]) and title not in EVERYBODYS and len(title) >= (2 if EAST.search(title) else LEAST_COMMON) and bool(family_of(work.authors[0]))


def name_of(work: Work) -> str:
    return f"{squeeze(work.titles[0])}|{family_of(work.authors[0])}"


def worth(row: dict[str, Any], work: Work) -> tuple:
    title = str(row.get("title") or "")
    language = str(row.get("lang") or "").lower()
    code = CODES.get(language, language[:2])
    return (
        not VOLUME.search(title), code == work.language.split("-")[0], FORMATS.get(str(row.get("format") or "").lower(), 0), squeeze(title) == squeeze(work.titles[0]),
        bool(row.get("seeders")), (row.get("filesize") or 0) < HEAVY, str(row.get("year") or ""))


def clean_author(row: dict[str, Any], work: Work) -> str:
    written = str(row.get("author") or "")
    return next((name for name in work.authors if is_in(family_of(name), fold(written))), written) if UNTIDY.search(written) else written


def best_of(rows: Iterable[dict[str, Any]], work: Work) -> list[dict[str, Any]]:
    wanted = set().union(*(names_of_title(title) for title in work.titles))
    fitting = [row for row in rows if isinstance(row, dict) and is_titled(names_of_title(str(row.get("title") or "")), wanted) and is_by(work, [str(row.get("author") or "")]) and FORMATS.get(str(row.get("format") or "").lower())]
    return [{**row, "author": clean_author(row, work)} for row in sorted(fitting, key=lambda row: worth(row, work), reverse=True)[:MOST_ROWS]]


def ask_catalogues(work: Work, origin: str) -> list[dict[str, Any]]:
    for family in list(dict.fromkeys(filter(None, map(family_of, work.authors))))[:MOST_ASKED]:
        asked = urllib.parse.urlencode({"catalog": "all", "title": work.titles[0], "author": family})
        try:
            with urllib.request.urlopen(f"{origin.rstrip('/')}/search?{asked}", timeout=SECONDS) as answer:
                rows = json.loads(answer.read())
        except urllib.error.HTTPError as refused:
            if refused.code != TOO_WIDE:
                raise
            rows = []
        if found := best_of(rows if isinstance(rows, list) else [], work):
            return found
    return []


class Known:
    def __init__(self, ask: Callable[[Work], list[dict[str, Any]]]):
        self.data, self.ask = Path(), ask

    def start(self, data: Path) -> None:
        self.data = Path(data)
        with contextlib.closing(self.connect()) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(SCHEMA)

    def connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.data / DATABASE, timeout=20, isolation_level=None)

    def rows(self, work: Work) -> list[dict[str, Any]] | None:
        with contextlib.closing(self.connect()) as conn:
            row = conn.execute("SELECT rows FROM searches WHERE name=? AND (rows<>'[]' OR asked_at>?)", (name_of(work), time.time() - AGAIN_SECONDS)).fetchone()
        return json.loads(row[0]) if row else None

    def look(self, work: Work) -> list[dict[str, Any]]:
        known = self.rows(work)
        if known is not None:
            return known
        rows = self.ask(work)
        with contextlib.closing(self.connect()) as conn:
            conn.execute("INSERT OR REPLACE INTO searches VALUES(?,?,?)", (name_of(work), json.dumps(rows, ensure_ascii=False), time.time()))
        return rows


def is_open(work: Work, book: Book) -> bool:
    title = squeeze(book.title)
    return any(len(name := squeeze(one)) >= LEAST_COMMON and title.startswith(name) for one in work.titles) and is_by(work, book.authors)


def door(work: list[Work], shelf: Shelf, known: Known, book: Book, without: set[str], is_now: bool) -> dict[str, Any] | None:
    if any(is_open(one, book) for one in work):
        return None
    items = list(dict.fromkeys(item for one in work for item in shelf.work(one, without)))
    if items:
        return {"items": items}
    askable = [one for one in work if is_askable(one)]
    if not askable:
        return None
    found = [known.look(one) if is_now else known.rows(one) for one in askable]
    rows = [row for some in found if some for row in some]
    return {"rows": rows if rows or None not in found else None}


def doors(items: list[dict[str, Any]], names: dict[str, dict[str, Any]], own: str, to: str | None, shelf: Shelf, known: Known, book: Book, without: set[str], only: str | None = None) -> dict[str, dict[str, Any]]:
    works = {key: door(work, shelf, known, book, without, key == only) for key, work in works_of(items, names, own, to).items() if only in (None, key)}
    people = {key: {"items": shelf.by(forms, without)} for key, forms in authors_in(items, names, to).items() if only in (None, key)}
    return {key: one for key, one in {**people, **works}.items() if one and one.get("items") != []}


def far_rows(context, conn: sqlite3.Connection, user, works: list[Work]) -> list[dict[str, Any]]:
    for work in filter(is_askable, works):
        rows = best_of(beyond.find(context, conn, user, TITLES, {"title": work.titles[0], "author": family_of(work.authors[0])}), work)
        if rows:
            return rows
    return []


def same_work(conn: sqlite3.Connection, item: str) -> set[str]:
    return {row[0] for row in conn.execute("SELECT o.id FROM items i JOIN items o ON o.id=i.id OR o.title=i.title AND o.authors=i.authors WHERE i.id=?", (item,))}


def handle(handler, conn: sqlite3.Connection, user, method: str, context) -> None:
    if method != "POST":
        raise context.ApiError(405, "not_allowed", "Use POST.")
    if handler.headers.get("X-Library-Account") != str(user["id"]):
        raise context.ApiError(403, "other_account", "This book belongs to another account.")
    said = handler.read_json(MOST_BODY)
    book, to, only, is_far = said.get("book"), said.get("to"), said.get("id"), said.get("far", False)
    if not isinstance(book, str) or not (to is None or isinstance(to, str) and to in LANGUAGES) or not (only is None or isinstance(only, str) and ITEM.fullmatch(only)) or is_far not in (False, True) or is_far and not only:
        raise context.ApiError(400, "invalid_request", "This request is not valid.")
    file = reading_shelf.file_named(conn, user, book)
    if not file:
        raise context.ApiError(404, "not_found", "This book is not here.")
    item = conn.execute("SELECT * FROM items WHERE id=?", (file["item_id"],)).fetchone()
    core = context.XRAYS.core(file["sha256"])
    names = core.direction(to)["names"] if to else {}
    if is_far:
        if not beyond.is_published(item):
            raise context.ApiError(403, "private_paper", "The words of a private paper stay here.")
        works = works_of(core.items, names, item["language"] or "", to).get(only, [])
        handler.send_json(200, {"doors": {only: {"rows": far_rows(context, conn, user, works)}}})
        return
    shelf, without = shelf_of(conn, user), same_work(conn, item["id"])
    conn.rollback()
    try:
        found = doors(core.items, names, item["language"] or "", to, shelf, context.DOORS, Book(item["id"], item["title"], tuple(beyond.authors_of(item))), without, only)
    except (OSError, ValueError):
        raise context.ApiError(502, "no_answer", "The catalogue service is not answering right now.") from None
    handler.send_json(200, {"doors": found})
