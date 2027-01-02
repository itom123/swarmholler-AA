from __future__ import annotations

import contextlib
import json
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Callable
from contextlib import AbstractContextManager
from itertools import zip_longest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, NamedTuple

import book_pages
import catalogues
import citations
import deep_index
import desk_answers
import desk_books
import doors

GAP, FOOTNOTES = KINDS = ("gap", "footnotes")
WEEK, AWAY_DAYS, PATIENCE, LONGEST = 7, 30, 2, 4
TOPIC_DAYS, MOST_TOPICS = 90, 40
LOOKED_TOPICS, LOOKED_WORKS, LOOKED_BOOKS = 6, 40, 60
LEAST, MOST = 2, 6
READ_SHARE = 0.1
MANY_PAGES, OF_ONE_AUTHOR = 8, 2
CITED = "Cited in the books you read"
READERS = "SELECT u.* FROM users u JOIN presence p ON p.user_id=u.id WHERE u.status='active' AND p.seen_at>=? ORDER BY u.id"
LATEST = "SELECT s.*, EXISTS(SELECT 1 FROM orders o JOIN json_each(s.works) w ON w.value=o.work_id WHERE o.user_id=s.user_id) AS is_used, EXISTS(SELECT 1 FROM answers a WHERE a.id=s.id AND a.seen_at IS NULL) AS is_waiting FROM suggestions s WHERE s.user_id=? ORDER BY s.made_at DESC, s.rowid DESC LIMIT 8"

Piece = Callable[[], AbstractContextManager[None]]


class Suggestion(NamedTuple):
    kind: str
    question: str
    finds: list[dict[str, Any]]


class Mention(NamedTuple):
    cited: citations.Cited
    books: dict[str, str]
    pages: int


def remember(conn: sqlite3.Connection, user_id: int, asked: dict[str, Any], works: list[str], now: str) -> None:
    name = doors.squeeze((asked["words"] or [asked["author"]])[0])
    if not name:
        return
    known = conn.execute("SELECT shown FROM topics WHERE user_id=? AND name=?", (user_id, name)).fetchone()
    shown = list(dict.fromkeys((*(json.loads(known[0]) if known else ()), *works)))
    with conn:
        conn.execute("INSERT OR REPLACE INTO topics(user_id, name, asked, shown, asked_at) VALUES(?,?,?,?,?)", (user_id, name, json.dumps(asked, ensure_ascii=False), json.dumps(shown), now))
        conn.execute("DELETE FROM topics WHERE user_id=?1 AND name NOT IN (SELECT name FROM topics WHERE user_id=?1 ORDER BY asked_at DESC LIMIT ?2)", (user_id, MOST_TOPICS))


def removed(conn: sqlite3.Connection, user_id: int, name: str, now: str) -> None:
    conn.execute("UPDATE suggestions SET removed_at=? WHERE id=? AND user_id=?", (now, name, user_id))


def readers(conn: sqlite3.Connection, now: datetime) -> list[sqlite3.Row]:
    return conn.execute(READERS, (int((now - timedelta(days=AWAY_DAYS)).timestamp()),)).fetchall()


def days_to_wait(latest: list[sqlite3.Row]) -> int:
    unused = 0
    for row in latest:
        if row["is_used"]:
            break
        unused += 2 if row["removed_at"] else 1
    return WEEK * 2 ** min(LONGEST, max(0, unused - PATIENCE))


def is_due(conn: sqlite3.Connection, user_id: int, now: datetime) -> bool:
    latest = conn.execute(LATEST, (user_id,)).fetchall()
    return not latest or not latest[0]["is_waiting"] and latest[0]["made_at"] <= deep_index.stamp(now - timedelta(days=days_to_wait(latest)))


def known_works(conn: sqlite3.Connection, user_id: int) -> set[str]:
    return {row[0] for row in conn.execute("SELECT w.value FROM suggestions s, json_each(s.works) w WHERE s.user_id=?1 UNION SELECT work_id FROM orders WHERE user_id=?1", (user_id,))}


def find(work: dict[str, Any], reason: str) -> dict[str, Any]:
    return {"work": catalogues.name_of(work), "kept": work, "reason": reason}


def gap(context, conn: sqlite3.Connection, user, now: datetime, piece: Piece) -> Suggestion | None:
    data, known = Path(context.DATA_DIR), known_works(conn, user["id"])
    conn.execute("DELETE FROM topics WHERE asked_at<?", (deep_index.stamp(now - timedelta(days=TOPIC_DAYS)),))
    conn.commit()
    for topic in conn.execute("SELECT * FROM topics WHERE user_id=? ORDER BY asked_at DESC LIMIT ?", (user["id"], LOOKED_TOPICS)).fetchall():
        asked = json.loads(topic["asked"])
        name = (asked["words"] or [asked["author"]])[0]
        conn.rollback()
        with piece():
            holdings = catalogues.Holdings(conn, user)
            named = {kept.sha256: kept for kept in holdings.books.values()}
            if desk_books.depths(data, named, [name]).get(name, desk_books.DEEP) >= desk_books.DEEP:
                conn.execute("DELETE FROM topics WHERE user_id=? AND name=?", (user["id"], topic["name"]))
                conn.commit()
                continue
            seen = known | set(json.loads(topic["shown"]))
            fresh = [work for work in catalogues.fresh(context, conn, user, holdings, {**asked, "limit": catalogues.SEEN}) if catalogues.name_of(work) not in seen and (name in work["found_by"] or len(work["found_by"]) > 1)][:MOST]
        if len(fresh) >= LEAST:
            return Suggestion(GAP, f"More on {name}", [find(work, f"Found with “{(work['found_by'] or [name])[0]}”.") for work in fresh])
    return None


def books_read(conn: sqlite3.Connection, user, named: dict[str, desk_books.Kept]) -> list[desk_books.Kept]:
    rows = sorted(desk_books.reading(conn, user["id"]).values(), key=lambda row: row["updated_at"], reverse=True)
    return [named[row["sha256"]] for row in rows if row["sha256"] in named and (row["marks"] or (desk_books.share_read(row) or 0) >= READ_SHARE)][:LOOKED_BOOKS]


def mentions(data: Path, books: list[desk_books.Kept], piece: Piece) -> list[Mention]:
    found: dict[tuple[str, str], Mention] = {}
    for kept in books:
        title = doors.TAIL.sub("", kept.row["title"]).strip() or kept.row["title"]
        own = doors.squeeze(title)
        with piece(), contextlib.closing(book_pages.connect(data, True)) as index:
            parts = [book_pages.text_of(row) for row in index.execute("SELECT p.text FROM pages p JOIN books b ON b.key=p.book WHERE b.sha256=? ORDER BY p.key", (kept.sha256,))]
            for cited in citations.cited(parts):
                key = citations.key_of(cited.author, cited.title)
                before = found.get(key, Mention(cited, {}, 0))
                found[key] = Mention(max(before.cited, cited, key=lambda one: len(one.title)), {**before.books, own: title}, before.pages + (0 if own in before.books else cited.pages))
    return list(found.values())


def in_order(found: list[Mention]) -> list[Mention]:
    ranked = sorted(found, key=lambda one: (-len(one.books), -one.pages, one.cited.title))
    often, by_book = [one for one in ranked if len(one.books) > 1], defaultdict(list)
    for one in ranked:
        if len(one.books) == 1 and one.pages >= MANY_PAGES:
            by_book[next(iter(one.books))].append(one)
    count: Counter[str] = Counter()
    chosen = []
    for one in (*often, *(one for row in zip_longest(*by_book.values()) for one in row if one)):
        family = doors.family_of(one.cited.author)
        count[family] += 1
        if count[family] <= OF_ONE_AUTHOR:
            chosen.append(one)
    return chosen


def cited_in(titles: list[str]) -> str:
    first = ", ".join(f"“{title}”" for title in titles[:2]) if len(titles) > 2 else " and ".join(f"“{title}”" for title in titles)
    return f"Cited in {first}{f' and {len(titles) - 2} more' if len(titles) > 2 else ''}."


def is_it(work: dict[str, Any], cited: citations.Cited) -> bool:
    return doors.is_titled(doors.names_of_title(work["title"]), doors.names_of_title(cited.title)) and doors.is_by(cited.work, catalogues.NAMES.split(work["author"]))


def footnotes(context, conn: sqlite3.Connection, user, now: datetime, piece: Piece) -> Suggestion | None:
    data, known = Path(context.DATA_DIR), known_works(conn, user["id"])
    holdings = catalogues.Holdings(conn, user)
    books = books_read(conn, user, {kept.sha256: kept for kept in holdings.books.values()})
    conn.rollback()
    missing = in_order([one for one in mentions(data, books, piece) if not holdings.shelf.work(one.cited.work)])
    finds: dict[str, dict[str, Any]] = {}
    for one in missing[:LOOKED_WORKS]:
        with piece():
            asked = {"words": [doors.TAIL.sub("", one.cited.title) or one.cited.title], "author": one.cited.author, "kind": "book", "languages": [], "from_year": 0, "to_year": 0, "limit": LEAST}
            work = next((work for work in catalogues.fresh(context, conn, user, holdings, asked) if is_it(work, one.cited)), None)
        if work and catalogues.name_of(work) not in known:
            finds.setdefault(catalogues.name_of(work), find(work, cited_in(list(one.books.values()))))
        if len(finds) == MOST:
            break
    return Suggestion(FOOTNOTES, CITED, list(finds.values())) if len(finds) >= LEAST else None


def suggest(context, conn: sqlite3.Connection, user, piece: Piece, now: datetime | None = None) -> str | None:
    at = now or datetime.now(timezone.utc)
    if not book_pages.is_made(Path(context.DATA_DIR)) or not is_due(conn, user["id"], at):
        return None
    last = conn.execute("SELECT kind FROM suggestions WHERE user_id=? ORDER BY made_at DESC LIMIT 1", (user["id"],)).fetchone()
    ways = (gap, footnotes) if last and last[0] == FOOTNOTES else (footnotes, gap)
    made = next((found for way in ways if (found := way(context, conn, user, at, piece))), None)
    if not made:
        return None
    name = desk_answers.add(conn, user["id"], None, made.question, made.finds, deep_index.stamp(at))
    conn.execute("INSERT INTO suggestions(id, user_id, kind, works, made_at) VALUES(?,?,?,?,?)", (name, user["id"], made.kind, json.dumps([one["work"] for one in made.finds]), deep_index.stamp(at)))
    conn.commit()
    return name
