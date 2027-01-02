from __future__ import annotations

import json
import re
import sqlite3
from array import array
from typing import Callable

import server  # isort: skip
import catalogue
import noted_files
import reading_shelf
import vault
from imprint import imprint

REASON = vault.SECOND_COPY
LEAST_MARKS = 8
NEAR = 0.5
SAME_TEXT = 0.9
SAME_PAGES = 0.85
FULLER = 1.03
FILLED = ("subtitle", "authors", "language", "year", "publisher", "isbn", "journal_name", "issn", "volume", "issue", "pages", "doi", "abstract", "description", "keywords", "subjects")
PREPRINT = re.compile(r"(?i)\barxiv:\s*[\w./-]+")
_GAPS = re.compile(r"[\s\-\u2010-\u2015]+")
_YEAR = re.compile(r"(?<!\d)(?:1[5-9]|20)\d\d(?!\d)")


def closeness(one: array, two: array) -> float:
    ours, theirs = set(one), set(two)
    small, large = sorted((len(ours), len(theirs)))
    return min(len(ours & theirs) / small, small / large) if small >= LEAST_MARKS else 0.0


def extra_of(item: sqlite3.Row) -> dict:
    return json.loads(item["extra"] or "{}")


def number_of(item: sqlite3.Row) -> str:
    return "".join(mark for mark in str(item["isbn"] or "").upper() if mark in "0123456789X")[-10:-1]


def is_same_text(share: float, said: dict) -> bool:
    few, many = sorted((said["pages"], said["pages_of_the_whole"]))
    return share >= SAME_TEXT and said["inside"] >= SAME_TEXT or said["same"] >= SAME_PAGES and few * FULLER >= many


def is_variation(one: sqlite3.Row, two: sqlite3.Row, said: dict) -> bool:
    if one["extension"] != two["extension"]:
        return True
    ours, theirs = (catalogue.volumes(catalogue.full_title(dict(item))) for item in (one, two))
    if ours and theirs and ours != theirs or len({bool(PREPRINT.search(" ".join(said[side][:2]))) for side in ("front", "front_of_the_whole")}) > 1:
        return True
    printed, printed_there = (imprint(said[side]) for side in ("front", "front_of_the_whole"))
    ours, theirs = ({isbn[-10:-1] for isbn in catalogue.printed_isbns(text)} for text in (printed, printed_there))
    digits, digits_there = (_GAPS.sub("", text) for text in (printed, printed_there))
    if any(isbn in digits_there for isbn in ours) or any(isbn in digits for isbn in theirs):
        return False
    if ours and theirs:
        return True
    ours, theirs = (set(_YEAR.findall(text)) for text in (printed, printed_there))
    if ours and theirs and ours != theirs:
        return True
    if number_of(one) and number_of(two) and number_of(one) != number_of(two):
        return True
    if any(one[field] and two[field] and one[field] != two[field] for field in ("year", "volume", "issue", "doi")):
        return True
    return bool(one["publisher"] and two["publisher"]) and not catalogue.same_house(one["publisher"], two["publisher"])


def on_shelf(conn: sqlite3.Connection, item: sqlite3.Row) -> bool:
    return conn.execute("SELECT 1 FROM reading_shelf WHERE sha256=? AND removed=0", (item["sha256"],)).fetchone() is not None


def has_reader(conn: sqlite3.Connection, item: sqlite3.Row) -> bool:
    is_read_here = reading_shelf.noted(conn, item, item["sha256"]) or conn.execute("SELECT 1 FROM kept_books WHERE item_id=?", (item["id"],)).fetchone()
    return bool(is_read_here) or noted_files.has_tablet_notes(conn, item["sha256"])


def was_restored(conn: sqlite3.Connection, item: sqlite3.Row) -> bool:
    return conn.execute("SELECT 1 FROM audit_log WHERE action='item.delete' AND target_id=? AND json_extract(detail_json,'$.reason')=?", (item["id"], REASON)).fetchone() is not None


def is_closed(item: sqlite3.Row) -> bool:
    return extra_of(item).get("route") == "wifi" or extra_of(item).get("arrival") == "waiting"


def opens(kept: sqlite3.Row, spare: sqlite3.Row) -> bool:
    return spare["visibility"] == "public" and kept["visibility"] != "public" and "thesis_file" not in extra_of(kept)


def choose(conn: sqlite3.Connection, one: sqlite3.Row, two: sqlite3.Row, words: tuple[int, int], has_drawings: Callable[[sqlite3.Row], bool]) -> tuple[sqlite3.Row, sqlite3.Row] | None:
    if any(is_closed(item) or was_restored(conn, item) for item in (one, two)):
        return None

    def worth(pair):
        item = pair[0]
        return not has_reader(conn, item), not on_shelf(conn, item), item["visibility"] != "public", item["created_at"], item["id"]

    first, second = sorted(((one, words[0]), (two, words[1])), key=worth)
    for (kept, size), (spare, other) in ((first, second), (second, first)):
        is_free = other <= size * FULLER and not has_reader(conn, spare)
        if is_free and not (spare["storage_key"].startswith(server.UPLOAD_KEY_PREFIX) and has_drawings(spare)) and not (opens(kept, spare) and has_drawings(kept)):
            return kept, spare
    return None


def merge(conn: sqlite3.Connection, kept: sqlite3.Row, spare: sqlite3.Row) -> bool:
    now = server.now_iso()
    with vault.writing(conn):
        moved = conn.execute(
            "UPDATE items SET deleted_at=?, deleted_by=owner_id, visibility='private', purge_after=?, updated_at=? WHERE id=? AND deleted_at IS NULL", (now, server.purge_moment(conn), now, spare["id"])).rowcount
        if not moved:
            return False
        taken = {field: spare[field] for field in FILLED if kept[field] in (None, "", "[]") and spare[field] not in (None, "", "[]")} if kept["kind"] == spare["kind"] else {}
        if opens(kept, spare):
            taken = {**taken, "visibility": "public", "published_at": now}
        if taken:
            conn.execute(f"UPDATE items SET {', '.join(f'{field}=?' for field in taken)}, updated_at=? WHERE id=?", (*taken.values(), now, kept["id"]))
        if spare["owner_id"] == kept["owner_id"]:
            conn.execute("UPDATE arrivals SET item_id=? WHERE item_id=? AND user_id=? AND state='ready'", (kept["id"], spare["id"], kept["owner_id"]))
        server.audit(conn, None, "item.delete", "item", spare["id"], {"reason": REASON, "kept": kept["id"], "was": spare["visibility"], "filled": sorted(taken)})
    return True
