from __future__ import annotations

import contextlib
import json
import sqlite3
import statistics
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import book_pages
import catalogues
import deep_index

QUESTIONS = Path(__file__).with_name("questions.json")
NOBODY = {"id": 0}
DAYS = 60
SEARCH_SECONDS = 20.0
LATEST = "SELECT month, made_at, topics FROM measures ORDER BY month DESC LIMIT 2"
ENDED = "SELECT state, created_at, changed_at FROM orders WHERE state IN ('ready','failed') AND reason IS NOT 'cancelled' AND changed_at>=?"
PROMISED = "SELECT result FROM way_results WHERE way=? AND seeds>=? AND tried_at>=?"

Piece = Callable[[], AbstractContextManager[None]]


def treated(data: Path, holdings: catalogues.Holdings, words: list[str]) -> int:
    with contextlib.closing(book_pages.connect(data, True)) as index:
        book_pages.in_time(index, SEARCH_SECONDS)
        search = book_pages.Search(index, {kept.sha256 for kept in holdings.books.values()})
        return len(set().union(*(search.treating(one) for one in words)))


def month(context, conn: sqlite3.Connection, piece: Piece, now: datetime | None = None) -> bool:
    at, data = now or datetime.now(timezone.utc), Path(context.DATA_DIR)
    name = f"{at:%Y-%m}"
    if not book_pages.is_made(data) or conn.execute("SELECT 1 FROM measures WHERE month=?", (name,)).fetchone():
        return False
    topics = []
    for question in json.loads(QUESTIONS.read_text(encoding="utf-8")):
        conn.rollback()
        with piece():
            holdings = catalogues.Holdings(conn, NOBODY)
            books = treated(data, holdings, question["topic"])
            started = time.monotonic()
            asked = {"words": question["words"], "author": "", "kind": "book", "languages": question.get("languages", []), "from_year": 0, "to_year": 0, "limit": catalogues.SEEN}
            found = catalogues.fresh(context, conn, NOBODY, holdings, asked)
            topics.append({"name": question["name"], "books": books, "ready": len(found), "seconds": round(time.monotonic() - started, 2)})
    with conn:
        conn.execute("INSERT OR REPLACE INTO measures(month, made_at, topics) VALUES(?,?,?)", (name, deep_index.stamp(at), json.dumps(topics, ensure_ascii=False)))
    return True


def minutes(began: str, ended: str) -> float:
    return (datetime.fromisoformat(ended) - datetime.fromisoformat(began)).total_seconds() / 60


def told(conn: sqlite3.Connection, now: datetime | None = None) -> dict[str, Any]:
    since = deep_index.stamp((now or datetime.now(timezone.utc)) - timedelta(days=DAYS))
    ended = conn.execute(ENDED, (since,)).fetchall()
    came = [minutes(row["created_at"], row["changed_at"]) for row in ended if row["state"] == "ready"]
    promised = [row[0] for row in conn.execute(PROMISED, (catalogues.TORRENT, catalogues.SEEDS[0], since)) if row[0] == "arrived" or row[0] in catalogues.FAULTS]
    last, *before = conn.execute(LATEST).fetchall() or (None,)
    topics = json.loads(last["topics"]) if last else []
    books_before = {one["name"]: one["books"] for one in json.loads(before[0]["topics"])} if before else {}
    return {
        "orders": {"ended": len(ended), "arrived": len(came), "minutes": round(statistics.median(came), 1) if came else None},
        "promises": {"made": len(promised), "kept": promised.count("arrived")},
        "seconds": round(statistics.median(one["seconds"] for one in topics), 1) if topics else None,
        "measuredAt": last["made_at"] if last else None,
        "topics": [{"name": one["name"], "books": one["books"], "ready": one["ready"], **({"more": one["books"] - books_before[one["name"]]} if one["name"] in books_before else {})} for one in topics]}
