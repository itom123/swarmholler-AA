from __future__ import annotations

import os
import re

import catalogue

SHELF = os.environ.get("BABEL_WEREAD_URL", "https://weread.qq.com").rstrip("/")
MOST_FOUND = 20
MOST_ASKED = 5
LIKE_START = 3
_HAN = re.compile(r"[\u3400-\u9fff]")
_ISBN = re.compile(r"\bisbn\"?:\"([\d-]{10,17})\"")
_YEAR = re.compile(r"\bpublishTime\"?:\"(\d{4})")
_SMALL = re.compile(r"/s_(?=[^/]+$)")


def is_chinese(title: str) -> bool:
    return bool(_HAN.search(title))


def start_of(title: str) -> str:
    return "".join(re.findall(r"\w", title))[:LIKE_START].lower()


def by_isbn(isbn: str, title: str) -> dict | None:
    listed = (catalogue.ask(f"{SHELF}/web/search/global", keyword=title, maxIdx=0, count=MOST_FOUND, fragmentSize=120) or {}).get("books") or []
    books = [book for entry in listed if (book := entry.get("bookInfo") or {}).get("cover", "").startswith("https://") and book.get("deepLink", "").startswith(f"{SHELF}/")]
    for book in [book for book in books if start_of(title) in start_of(book.get("title") or "")][:MOST_ASKED]:
        page = catalogue.page(book["deepLink"]) or ""
        if isbn in (re.sub("-", "", found) for found in _ISBN.findall(page)):
            year = _YEAR.search(page)
            return {"title": book["title"], "year": int(year.group(1)) if year else None, "publisher": book.get("publisher") or "", "cover": _SMALL.sub("/t9_", book["cover"])}
    return None
