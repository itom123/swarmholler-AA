from __future__ import annotations

import random
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from typing import Any

from . import darkroom, ledger

ROOT = Path(__file__).resolve().parent.parent
INTO = ("zh-Hans", "zh-Hans", "zh-Hans", "en", "en", "zh-Hant", "ja", "ko", "de", "fr", "es", "ru", "it", "pt", "ar", "he", "th", "vi", "hi")
UNKNOWN_PAGES, NEWEST_DAYS = 24, 14


def rules() -> Any:
    if str(ROOT / "babel") not in sys.path:
        sys.path.append(str(ROOT / "babel"))
    import page_reports

    return page_reports


def library() -> sqlite3.Connection:
    return sqlite3.connect(f"file:{(darkroom.library_data() / 'user-library.sqlite3').as_posix()}?mode=ro", uri=True, timeout=30)


def books() -> list[dict[str, Any]]:
    watch_of = rules().watch_of
    with closing(library()) as open_library:
        rows = open_library.execute(
            "SELECT i.id, f.sha256, f.extension, f.page_count, COALESCE(i.language, ''), f.created_at FROM items i JOIN item_files f ON f.item_id=i.id "
            "WHERE i.deleted_at IS NULL AND f.extension IN ('pdf', 'epub') ORDER BY i.id"
        ).fetchall()
        return [dict(zip(("item", "sha256", "extension", "pages", "language", "added"), row)) for row in rows if watch_of(open_library, row[0]) == "full"]


def is_watched(items: set[str]) -> set[str]:
    watch_of = rules().watch_of
    with closing(library()) as open_library:
        return {item for item in items if item and watch_of(open_library, item) == "full"}


def kept_languages(sha256: str) -> list[str]:
    folder = darkroom.library_data() / "translations" / sha256[:2] / sha256
    return sorted(path.stem for path in folder.glob("*.jsonl")) if folder.is_dir() else []


def page_in(book: dict[str, Any], chance: random.Random) -> dict[str, Any]:
    known = kept_languages(book["sha256"])
    own = re.split(r"[-_]", book["language"].lower())[0]
    to = chance.choice(known or [one for one in INTO if one.split("-")[0] != own])
    page = chance.randint(1, max(1, book["pages"] or UNKNOWN_PAGES))
    return {"item": book["item"], "sha256": book["sha256"], "page": page, "to": to, "layout": chance.choice(("place", "place", "place", "both")), "shape": chance.choice(("desk", "phone"))}


def choose(amount: int, seed: str = "") -> list[dict[str, Any]]:
    chance = random.Random(seed or None)
    visits = ledger.read(ledger.HOME / "visits.json", {})
    fresh = ledger.stamp(ledger.ago(days=NEWEST_DAYS))
    order = sorted(books(), key=lambda book: (visits.get(book["item"], ""), book["added"] < fresh, not kept_languages(book["sha256"]), chance.random()))
    return [page_in(book, chance) for book in order[:amount]]


def visited(pages: list[dict[str, Any]]) -> None:
    known = {book["item"] for book in books()}
    visits = {item: at for item, at in ledger.read(ledger.HOME / "visits.json", {}).items() if item in known}
    visits.update({page["item"]: ledger.stamp() for page in pages})
    ledger.write(ledger.HOME / "visits.json", visits)


def sample(amount: int, seed: str) -> list[dict[str, Any]]:
    chance, known = random.Random(seed), books()
    return [page_in(book, chance) for book in chance.sample(known, min(amount, len(known)))]
