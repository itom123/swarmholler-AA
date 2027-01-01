from __future__ import annotations

import re
import sqlite3
from collections import Counter
from collections.abc import Iterable

import book_pages

AROUND = 10
EDGE = 64
LEAST_VOTES, SHARE, CLEAR = 5, 0.5, 2
NUMBER = re.compile(r"(?<![\w.,:/-])\d{1,4}(?![\w,:/-]|\.\d)")


def edges(parts: list[str], after: str) -> set[int]:
    last = parts[-1]
    shared = next((size for size in range(min(len(last), len(after), book_pages.TAIL), 7, -1) if last.endswith(after[:size])), 0)
    end = last[:len(last) - shared]
    return {int(number) for edge in (parts[0][:EDGE], end[-EDGE:]) for number in NUMBER.findall(edge)}


def told_by(index: sqlite3.Connection, sha256: str, page: int) -> int | None:
    rows = index.execute(
        "SELECT p.number, p.text FROM pages p JOIN books b ON b.key=p.book WHERE b.sha256=? AND p.number BETWEEN ? AND ? ORDER BY p.key", (sha256, page - AROUND, page + AROUND + 1)).fetchall()
    texts: dict[int, list[str]] = {}
    for row in rows:
        texts.setdefault(row["number"], []).append(book_pages.text_of(row))
    near = [number for number in texts if number <= page + AROUND]
    votes = Counter(number - value for number in near for value in edges(texts[number], texts.get(number + 1, [""])[0]))
    best = votes.most_common(2)
    if not best or best[0][1] < max(LEAST_VOTES, SHARE * len(near)) or len(best) > 1 and best[0][1] < CLEAR * best[1][1]:
        return None
    return page - best[0][0] if page > best[0][0] else None


def printed(index: sqlite3.Connection, sha256: str, pages: Iterable[int]) -> dict[int, int]:
    return {page: number for page in pages if (number := told_by(index, sha256, page)) is not None}
