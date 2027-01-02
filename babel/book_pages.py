from __future__ import annotations

import contextlib
import json
import math
import re
import sqlite3
import time
import unicodedata
import zlib
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any, NamedTuple

import reading_shelf
from scry_lines import WIDE, Line, Unfit, is_sentence, quoted

DATABASE = "book-pages.sqlite3"
VERSION = 1
KINDS = ("pdf", "epub", "txt")
LONGEST_PART, PART = 3600, 1800
TAIL = 160
LEAST_LETTERS = 200
SHOWN, BEFORE, LEAST_ROOM = 210, 84, 32
SEEN = 90
TRIED_PAGES = 4
CLOSED = ".!?\"\u201d\u2019)\u3002\uff01\uff1f\u300d\u2026"
MOST_SIGNS, LISTED = 0.16, 0.4
EDGES = " ,.;:!?)\u3001\u3002\uff0c\uff1b\uff1a\uff01\uff1f\uff09\u201d\u300d"
WINDOW = 140
WORDS_AT_MOST = 12
LOOKED_AT = 600
BOOKS = 24
SECONDS, STEPS = 3.0, 20_000
LONGEST_QUERY = 1200
LOOKED_AT_LINES = 120
SURE = 0.5
MUCH = 0.18
NEAR = 12
NEAR_TOPIC, PAGES_OF_A_TOPIC = 8, 10
SMALL = frozenset(
    """a also am an and any are as at au aus auf be been but by can de dem den der des did die do does du ein eine el en es est et for from had has have he her him his how i il im in ist into is it its
    la las le les lo los mit my ne nicht no non not of on or our par pas per pour qui que she si so su sur than that the their them then there these they this those to too un una und une up us van very von
    was we were what when where which who will with would you your zu zum zur""".split())
SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
  key     INTEGER PRIMARY KEY,
  sha256  TEXT NOT NULL UNIQUE,
  state   TEXT NOT NULL CHECK (state IN ('read', 'silent', 'failed')),
  parts   INTEGER NOT NULL DEFAULT 0,
  tries   INTEGER NOT NULL DEFAULT 1,
  read_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS pages (
  key     INTEGER PRIMARY KEY,
  book    INTEGER NOT NULL REFERENCES books(key),
  number  INTEGER NOT NULL,
  text    BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS pages_book ON pages(book);
CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(body, content='', contentless_delete=1, tokenize='unicode61 remove_diacritics 2');
CREATE VIRTUAL TABLE IF NOT EXISTS said USING fts5vocab(words, 'row');
"""
FAR_EAST = WIDE + "\uac00-\ud7af"
RUN = re.compile(rf"[{FAR_EAST}]+")
LETTER = re.compile(rf"[{FAR_EAST}]")
UNIT = re.compile(rf"[{FAR_EAST}]|[^\W_{FAR_EAST}]+")
TERM = re.compile(rf"[{FAR_EAST}]+|[^\W_{FAR_EAST}]{{3,}}\*|[^\W_{FAR_EAST}]+")
BROKEN = re.compile(r"(?<=[^\W\d_])(?:[-\u00ad\u2010]\s*\n\s*|[\u0002\ufffe]\s*)(?=[^\W\d_])")
SPLIT = re.compile(rf"(?<=[{WIDE}])\s+(?=[{WIDE}])")
SENTENCE = re.compile(r"[.!?\u2026][\"\u201d\u2019)\]]*\s+(?=[\"\u201c\u2018(\[]*[^\W\d_a-z])|[\u3002\uff01\uff1f][\u201d\u300d\u300f]?")
ENDS = (". ", "。", "! ", "? ", "” ", " ")


class Found(NamedTuple):
    sha256: str
    number: int
    count: int
    line: dict[str, Any]


def connect(data: Path, is_read_only: bool = False) -> sqlite3.Connection:
    place = Path(data) / DATABASE
    conn = sqlite3.connect(place.as_uri() + "?mode=ro", uri=True, timeout=5, isolation_level=None) if is_read_only else sqlite3.connect(str(place), timeout=20, isolation_level=None)
    conn.row_factory = sqlite3.Row
    return conn


def create(data: Path) -> None:
    with contextlib.closing(connect(data)) as conn:
        fits = conn.execute("PRAGMA user_version").fetchone()[0] in (0, VERSION)
    if not fits:
        for path in Path(data).glob(f"{DATABASE}*"):
            path.unlink()
    with contextlib.closing(connect(data)) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)
        conn.execute(f"PRAGMA user_version={VERSION}")


def is_made(data: Path) -> bool:
    return (Path(data) / DATABASE).is_file()


@contextlib.contextmanager
def writing(conn: sqlite3.Connection) -> Iterator[None]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.rollback()
        raise
    conn.commit()


def tidy(text: str) -> str:
    return SPLIT.sub("", " ".join(BROKEN.sub("", unicodedata.normalize("NFC", text)).replace("\0", " ").split()))


def cut(text: str) -> list[str]:
    parts = []
    while len(text) > LONGEST_PART:
        at = next((found + len(end) for end in ENDS if (found := text.rfind(end, PART // 2, PART)) >= 0), PART)
        parts.append(text[:at].strip())
        text = text[at:]
    return [*parts, text.strip()]


def parts_of(pages: list[str]) -> list[tuple[int, str]]:
    parts = [(number, part) for number, page in enumerate(pages, 1) for part in cut(tidy(page)) if part]
    following = [text for _, text in parts[1:]] + [""]
    return [(number, f"{text} {whole_words(after, TAIL)}".strip()) for (number, text), after in zip(parts, following)]


def pairs(run: str) -> str:
    return " ".join(run[at:at + 2] for at in range(len(run) - 1)) if len(run) > 1 else run


def spoken(text: str) -> str:
    return RUN.sub(lambda run: f" {pairs(run[0])} ", unicodedata.normalize("NFKC", text))


def fold(text: str) -> str:
    return "".join(mark for mark in unicodedata.normalize("NFKD", text).casefold() if not unicodedata.combining(mark)) if not text.isascii() else text.lower()


def add(conn: sqlite3.Connection, sha256: str, pages: list[str], now: float) -> bool:
    parts = parts_of(pages)
    has_words = sum(len(text) for _, text in parts) >= LEAST_LETTERS
    parts = parts if has_words else []
    with writing(conn):
        forget(conn, sha256)
        book = conn.execute("INSERT INTO books(sha256, state, parts, read_at) VALUES(?,?,?,?)", (sha256, "read" if has_words else "silent", len(parts), now)).lastrowid
        for number, text in parts:
            key = conn.execute("INSERT INTO pages(book, number, text) VALUES(?,?,?)", (book, number, zlib.compress(text.encode("utf-8", "replace"), 6))).lastrowid
            conn.execute("INSERT INTO words(rowid, body) VALUES(?,?)", (key, spoken(text)))
    return has_words


def forget(conn: sqlite3.Connection, sha256: str) -> None:
    row = conn.execute("SELECT key FROM books WHERE sha256=?", (sha256,)).fetchone()
    if row:
        conn.execute("DELETE FROM words WHERE rowid IN (SELECT key FROM pages WHERE book=?)", (row["key"],))
        conn.execute("DELETE FROM pages WHERE book=?", (row["key"],))
        conn.execute("DELETE FROM books WHERE key=?", (row["key"],))


def fail(conn: sqlite3.Connection, sha256: str, now: float) -> None:
    conn.execute("INSERT INTO books(sha256, state, read_at) VALUES(?,'failed',?) ON CONFLICT(sha256) DO UPDATE SET state='failed', tries=tries+1, read_at=excluded.read_at", (sha256, now))


def quote(text: str) -> str:
    return '"' + text.replace('"', '""') + '"'


def terms_of(query: str) -> list[str]:
    return [fold(term) for term in TERM.findall(unicodedata.normalize("NFKC", query))]


def pieces(term: str) -> list[str]:
    if len(term) < 4 or not LETTER.search(term):
        return [term]
    cuts = [*range(0, len(term) - 1, 2), len(term)]
    return [term[first:last] for first, last in zip(cuts, cuts[1:])]


def units_of(text: str) -> list[tuple[str, int, int]]:
    return [(fold(unit[0]), *unit.span()) for unit in UNIT.finditer(text)]


def standing(text: str, signs: list[str]) -> tuple[int, int] | None:
    units = units_of(text)
    words = [unit for unit, _, _ in units]
    last = len(signs) - 1
    for at in range(len(words) - last):
        if words[at] == signs[0] and words[at:at + last] == signs[:last] and words[at + last].startswith(signs[last]):
            return units[at][1], units[at + last][2]
    return None


def is_open(term: str, terms: list[str]) -> bool:
    return len(term) == 1 if LETTER.search(term) else term[-1] == "*" or term == terms[-1] and len(term) > 2


def telling(terms: list[str]) -> list[str]:
    return list(dict.fromkeys(term for term in terms if term not in SMALL and (len(term) > 1 or LETTER.search(term))))[:WORDS_AT_MOST]


def matches(terms: list[str], said: list[str]) -> list[str]:
    words = [quote(spoken(term).strip()) + ("*" if is_open(term, terms) else "") for term in terms]
    together = quote(" ".join(spoken(term).strip() for term in said)) + ("*" if is_open(said[-1], said) else "")
    return [*([together] if len(said) > 1 else []), *([f"NEAR({' '.join(words)}, {NEAR})"] if len(words) > 1 else []), " AND ".join(words)]


def places(units: list[tuple[str, int, int]], terms: list[str]) -> list[tuple[int, int, int]]:
    words = [unit for unit, _, _ in units]
    found = []
    for number, term in enumerate(terms):
        signs = list(term) if LETTER.search(term) else [term.rstrip("*")]
        is_prefix = len(signs) == 1 and is_open(term, terms)
        for at in range(len(words) - len(signs) + 1):
            if words[at] == signs[0] and words[at:at + len(signs)] == signs or is_prefix and words[at].startswith(signs[0]):
                found.append((units[at][1], units[at + len(signs) - 1][2], number))
    return sorted(found)


def closest(text: str, terms: list[str]) -> tuple[int, int, list[tuple[int, int]]] | None:
    found = places(units_of(text), terms)
    best = None
    for first, (start, _, _) in enumerate(found):
        seen, end = set(), start
        for _, stop, number in found[first:]:
            if stop - start > WINDOW and seen:
                break
            if number not in seen:
                seen.add(number)
                end = stop
        rank = (len(seen), start - end)
        if best is None or rank > best[0]:
            best = (rank, start, end)
    return best and (*best[1:], joined(text, ((start, stop) for start, stop, _ in found if start >= best[1] and stop <= best[2])))


def joined(text: str, spans: Iterable[tuple[int, int]]) -> list[tuple[int, int]]:
    whole: list[tuple[int, int]] = []
    for start, stop in spans:
        if whole and not text[whole[-1][1]:start].strip():
            whole[-1] = (whole[-1][0], max(stop, whole[-1][1]))
        else:
            whole.append((start, stop))
    return whole


def whole_words(text: str, most: int, is_tail: bool = False) -> str:
    if len(text) <= most:
        return text
    if is_tail:
        kept = text[-most:]
        space = kept.find(" ")
        return kept[space + 1:] if 0 <= space < most // 2 else kept
    kept = text[:most]
    space = kept.rfind(" ")
    return kept[:space] if space > most // 2 else kept


def shown(before: str, hit: str, after: str, marks: list[tuple[int, int]] | None = None) -> dict[str, Any]:
    size = 2 if len(LETTER.findall(hit)) * 2 > len(hit) else 1
    most, least = SHOWN // size - len(hit), LEAST_ROOM // size
    ahead = whole_words(before, max(least, min(BEFORE // size, most - BEFORE // size)), True)
    starts = [found.end() for found in SENTENCE.finditer(ahead)]
    is_start = bool(starts) or len(ahead) == len(before)
    ahead = ahead[starts[-1]:] if starts else ahead
    behind = whole_words(after, max(least, most - len(ahead)))
    ends = [found.end() for found in SENTENCE.finditer(behind) if found.end() >= least]
    is_end = bool(ends) or len(behind) == len(after) and after.rstrip()[-1:] in CLOSED
    behind = behind[:ends[-1]].rstrip() if ends else behind
    return {
        "before": ahead if is_start else "\u2026" + ahead.lstrip(EDGES), "hit": hit, "after": behind if is_end else behind.rstrip(EDGES) + "\u2026",
        "marks": marks or [(0, len(hit))], "seek": whole_words(hit + after, SEEN // size)}


def is_prose(line: dict[str, Any]) -> bool:
    text = line["before"] + line["hit"] + line["after"]
    return sum(not (sign.isalpha() or sign.isspace()) for sign in text) < MOST_SIGNS * len(text)


def around(text: str, start: int, end: int, marks: Iterable[tuple[int, int]] = ()) -> dict[str, Any]:
    return shown(text[:start], text[start:end], text[end:], [(first - start, last - start) for first, last in marks])


def text_of(row: sqlite3.Row) -> str:
    return zlib.decompress(row["text"]).decode("utf-8")


class Search:
    def __init__(self, conn: sqlite3.Connection, allowed: Iterable[str] | None, without: Iterable[str] = ()):
        self.conn = conn
        self.allowed = None if allowed is None else set(allowed)
        self.without = set(without)

    def rows(self, match: str, most: int) -> list[sqlite3.Row]:
        kept, values = "", []
        if self.allowed is not None:
            kept += " AND b.sha256 IN (SELECT value FROM json_each(?))"
            values.append(json.dumps(sorted(self.allowed)))
        if self.without:
            kept += " AND b.sha256 NOT IN (SELECT value FROM json_each(?))"
            values.append(json.dumps(sorted(self.without)))
        return self.conn.execute(
            f"SELECT p.key, p.number, b.sha256, words.rank AS place FROM words JOIN pages p ON p.key=words.rowid JOIN books b ON b.key=p.book WHERE words MATCH ?{kept} ORDER BY words.rank LIMIT ?",
            (match, *values, most)).fetchall()

    def text(self, key: int) -> str:
        return text_of(self.conn.execute("SELECT text FROM pages WHERE key=?", (key,)).fetchone())

    def place(self, row: sqlite3.Row, text: str, spot: tuple[int, ...]) -> tuple[int, str, int]:
        if spot[0] < len(text) - TAIL - 1:
            return row["number"], text, 0
        following = self.conn.execute("SELECT n.number, n.text FROM pages n JOIN pages p ON p.key=? AND n.book=p.book AND n.key=p.key+1", (row["key"],)).fetchone()
        whole = text_of(following) if following else ""
        at = whole.find(text[spot[0]:])
        return (following["number"], whole, at - spot[0]) if 0 <= at < TAIL else (row["number"], text, 0)

    def found(self, row: sqlite3.Row, text: str, spot: tuple[int, int, list[tuple[int, int]]], count: int = 1) -> Found:
        number, page, by = self.place(row, text, spot)
        start, end, marks = spot
        return Found(row["sha256"], number, count, around(page, start + by, end + by, [(first + by, last + by) for first, last in marks]))

    def count(self, word: str) -> int:
        row = self.conn.execute("SELECT doc FROM said WHERE term=?", (fold(word),)).fetchone()
        return row["doc"] if row else 0

    def best_of(self, pages: list[sqlite3.Row], terms: list[str], signs: list[str]) -> tuple[float, Found] | None:
        place = pages[0]["place"] * (1 + MUCH * math.log2(len(pages)))
        first = None
        for row in pages[:TRIED_PAGES]:
            text = self.text(row["key"])
            whole = standing(text, signs) if len(signs) > 1 else None
            spot = (*whole, [whole]) if whole else closest(text, terms)
            if not spot:
                continue
            found = self.found(row, text, spot, len(pages))
            if is_prose(found.line):
                return place, found
            first = first or found
        return first and (place * LISTED, first)

    def with_words(self, terms: list[str], said: list[str], tries: Iterable[str] = ()) -> list[Found]:
        found: dict[str, Found] = {}
        signs = UNIT.findall(" ".join(said))
        for match in tries or matches(terms, said):
            works: dict[str, list[sqlite3.Row]] = {}
            for row in self.rows(match, LOOKED_AT):
                if row["sha256"] not in found:
                    works.setdefault(row["sha256"], []).append(row)
            best = filter(None, (self.best_of(pages, terms, signs) for pages in list(works.values())[:BOOKS * 2]))
            found.update((one.sha256, one) for _, one in sorted(best, key=lambda placed: placed[0]))
            if len(found) >= BOOKS:
                break
        return list(found.values())[:BOOKS]

    def with_line(self, query: str) -> list[Found]:
        try:
            line = Line(query, self.count)
        except Unfit:
            return []
        words = [quote(fold(word)) for word in line.words]
        tries = [" OR ".join(quote(pairs(piece)) for piece in line.phrases)] if line.wide else [
            " AND ".join(words), " OR ".join("(" + " AND ".join(words[:at] + words[at + 1:]) + ")" for at in range(len(words))) if len(words) > 3 else ""]
        for match in filter(None, tries):
            best: dict[str, tuple[float, Found]] = {}
            for row in self.rows(match, LOOKED_AT_LINES):
                proof = line.proof(self.text(row["key"]))
                if proof and proof["share"] >= SURE and proof["share"] > best.get(row["sha256"], (0,))[0]:
                    best[row["sha256"]] = (proof["share"], Found(row["sha256"], row["number"], 1, shown(proof["before"], proof["hit"], proof["after"])))
            if best:
                return [found for _, found in sorted(best.values(), key=lambda one: -one[0])[:BOOKS]]
        return []

    def depth(self, query: str) -> int:
        return len(self.treating(query))

    def treating(self, query: str) -> set[int]:
        terms = telling(terms_of(query))
        if not terms:
            return set()
        words = [quote(spoken(term).strip().rstrip("*")) + ("*" if term[-1] == "*" else "") for term in terms]
        match = f"NEAR({' '.join(words)}, {NEAR_TOPIC})" if len(words) == 2 else " AND ".join(words)
        kept, values = ("", []) if self.allowed is None else (" AND b.sha256 IN (SELECT value FROM json_each(?))", [json.dumps(sorted(self.allowed))])
        return {row[0] for row in self.conn.execute(
            f"SELECT p.book FROM words JOIN pages p ON p.key=words.rowid JOIN books b ON b.key=p.book WHERE words MATCH ?{kept} GROUP BY p.book HAVING count(*)>=?", (match, *values, PAGES_OF_A_TOPIC))}

    def find(self, query: str) -> list[Found]:
        phrase = quoted(query)
        if is_line(query):
            return self.exactly(phrase or query) or self.with_line(phrase or query)
        said = terms_of(query)
        terms = telling(said)
        if not terms:
            return []
        found = self.with_words(terms, said)
        apart = [piece for term in terms for piece in pieces(term)]
        return found if found or apart == terms else self.with_words(apart, apart)

    def nearly(self, query: str) -> list[Found]:
        said = terms_of(query)
        terms = telling(said)
        words = [quote(spoken(term).strip()) + ("*" if is_open(term, terms) else "") for term in terms]
        most = " OR ".join("(" + " AND ".join(words[:at] + words[at + 1:]) + ")" for at in range(len(words)))
        return self.with_words(terms, said, [most]) if len(words) > 1 else []

    def exactly(self, text: str) -> list[Found]:
        said = " ".join(TERM.findall(spoken(text)))
        signs = UNIT.findall(" ".join(terms_of(text)))
        works: dict[str, Found] = {}
        for row in self.rows(quote(said), LOOKED_AT_LINES):
            if row["sha256"] in works:
                continue
            page = self.text(row["key"])
            if spot := standing(page, signs):
                works[row["sha256"]] = self.found(row, page, (*spot, [spot]))
        return list(works.values())[:BOOKS]


def books_of(conn: sqlite3.Connection, user) -> dict[str, tuple[str, str]]:
    rows = conn.execute(
        f"SELECT f.sha256, i.id, lower(f.extension) AS extension FROM {reading_shelf.STORED} WHERE {reading_shelf.VISIBLE} ORDER BY {reading_shelf.OWN_FIRST}", {"user": user["id"], "admin": False}).fetchall()
    found: dict[str, tuple[str, str]] = {}
    for row in rows:
        found.setdefault(row["sha256"], (row["id"], row["extension"]))
    return found


def same_work(conn: sqlite3.Connection, item: str) -> list[str]:
    return [row[0] for row in conn.execute(
        "SELECT f.sha256 FROM items i JOIN items o ON o.id=i.id OR o.title=i.title AND o.authors=i.authors JOIN item_files f ON f.item_id=o.id WHERE i.id=?", (item,))]


def in_time(index: sqlite3.Connection, seconds: float) -> None:
    until = time.monotonic() + seconds
    index.set_progress_handler(lambda: time.monotonic() > until, STEPS)


def is_line(query: str) -> bool:
    return bool(quoted(query)) or is_sentence(query)


def told(found: Found, item: str, extension: str) -> dict[str, Any]:
    return {"item": item, "page" if extension == "pdf" else "chapter": found.number, "count": found.count, "line": found.line}


def answer(data: Path, conn: sqlite3.Connection, user, query: str, but: str = "") -> dict[str, Any]:
    books = books_of(conn, user)
    if not is_made(data) or not query.strip():
        return {"finds": [], "isLine": False}
    with contextlib.closing(connect(data, True)) as index:
        in_time(index, SECONDS)
        try:
            finds = Search(index, books, same_work(conn, but) if but else ()).find(query[:LONGEST_QUERY])
        except sqlite3.OperationalError as trouble:
            if "interrupted" not in str(trouble):
                raise
            finds = []
    return {"finds": [told(found, *books[found.sha256]) for found in finds if found.sha256 in books], "isLine": is_line(query)}
