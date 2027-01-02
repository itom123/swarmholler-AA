from __future__ import annotations

import contextlib
import hashlib
import json
import re
import sqlite3
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

import arrivals
import beyond
import deep_index
import desk_books
import doors
from book_names import tongue_of, volume_of
from plain_title import plain

KEPT_DAYS, MOST_KEPT = 14, 3000
GOOD, SEEN = 5, 20
MOST_BODY = 15_000
HERE, ON_THE_WAY, READY, UNCERTAIN, NOT_AVAILABLE = "here", "on_the_way", "ready", "uncertain", "not_available"
TORRENT, PACKAGE = "torrent", "package"
LESSON_DAYS, UNCERTAIN_AFTER, NOT_AFTER = 30, 2, 3
FAULTS = ("silent", "not_found", "unreadable", "interrupted")
PROMISE_DAYS, PROMISES, KEPT_SHARE, SEEDS = 60, 20, 0.95, (5, 8, 12, 20)
NAMES = re.compile(r"\s*(?:;|&|\band\b|\bund\b|\bet\b)\s*")
TIMES = {"manycopies": "a few seconds", "open": "a few seconds", "file": "a few minutes"}
HOURS = "can take hours"
REASONS = {"format": "The library cannot open this kind of file.", "too_large": "The file is too large for the vault."}
NOBODY = "No source has it now."
NOTHING = "No catalogue has these words. Use the words of a title, in English, in the language of the topic and in Latin letters, and fewer of them."
SILENT = "These did not answer in time: {}. Ask again later for the rest."
MORE = ("title", "author", "year", "lang", "format", "md5", "doi", "filesize", "content_type")
WORK_ID = re.compile(r"w_[0-9a-f]{12}")


def stamp(seconds: float | None = None) -> str:
    return deep_index.stamp(datetime.fromtimestamp(time.time() if seconds is None else seconds, timezone.utc))


def lessons(conn: sqlite3.Connection, now: float | None = None) -> dict[str, int]:
    since = stamp((now or time.time()) - LESSON_DAYS * 86400)
    failures: dict[str, int] = defaultdict(int)
    for row in conn.execute("SELECT place, result FROM way_results WHERE way IN (?,?) AND tried_at>=? ORDER BY tried_at", (TORRENT, PACKAGE, since)):
        failures[row[0]] = 0 if row[1] == "arrived" else failures[row[0]] + (row[1] in FAULTS)
    return {place: count for place, count in failures.items() if count >= UNCERTAIN_AFTER}


def least_seeds(conn: sqlite3.Connection, now: float | None = None) -> int:
    since = stamp((now or time.time()) - PROMISE_DAYS * 86400)
    promised = [row for row in conn.execute("SELECT seeds, result FROM way_results WHERE way=? AND seeds>=? AND tried_at>=?", (TORRENT, SEEDS[0], since)) if row[1] == "arrived" or row[1] in FAULTS]
    for least in SEEDS:
        kept = [row[1] == "arrived" for row in promised if row[0] >= least]
        if len(kept) < PROMISES or sum(kept) >= KEPT_SHARE * len(kept):
            return least
    return SEEDS[-1]


def learned(work: dict[str, Any], failures: dict[str, int]) -> dict[str, Any]:
    if not any(edition.get("place") in failures for edition in work["editions"]):
        return work
    changed = []
    for edition in work["editions"]:
        failed = failures.get(edition.get("place") or "", 0)
        state = NOT_AVAILABLE if failed >= NOT_AFTER else UNCERTAIN if failed and edition["state"] == READY else edition["state"]
        changed.append(edition if state == edition["state"] else {**edition, "state": state, "reason": "failed_before"})
    order = (READY, UNCERTAIN, NOT_AVAILABLE)
    changed.sort(key=lambda edition: order.index(edition["state"]))
    return {**work, "editions": changed, "state": changed[0]["state"], "reason": changed[0]["reason"]}


def ask(context, user, said: dict[str, Any]) -> dict[str, Any]:
    try:
        status, answer, _ = beyond.ask_service(context, user, "wide", said)
    except (OSError, ValueError):
        raise context.ApiError(502, "no_answer", "The catalogues did not answer. Try again in a moment.") from None
    if status != 200 or not isinstance(answer, dict) or not isinstance(answer.get("works"), list):
        message = answer.get("error") if isinstance(answer, dict) else None
        raise context.ApiError(status if status >= 400 else 502, "refused", message if isinstance(message, str) else "The catalogues did not answer. Try again in a moment.")
    return answer


def isbn13(text: Any) -> str:
    sign = re.sub(r"[^0-9X]", "", str(text or "").upper())
    if len(sign) != 10:
        return sign if len(sign) == 13 else ""
    body = "978" + sign[:9]
    return body + str(-sum(int(digit) * (3 if place % 2 else 1) for place, digit in enumerate(body)) % 10)


class Holdings:
    def __init__(self, conn: sqlite3.Connection, user):
        self.conn, self.user = conn, user
        self.books = desk_books.books(conn, user)
        self.shelf = doors.shelf_of(conn, user)
        self.by_isbn = {isbn: name for name, kept in self.books.items() if (isbn := isbn13(kept.row["isbn"]))}
        self.by_sum = {kept.sha256: name for name, kept in self.books.items()}
        self.coming = {row[0] for row in conn.execute("SELECT found FROM arrivals WHERE user_id=?1 AND state='coming' UNION SELECT work_id FROM orders WHERE user_id=?1 AND state='coming'", (user["id"],))}

    def book(self, work: dict[str, Any]) -> str | None:
        editions = work["editions"]
        sums = json.dumps([edition["md5"] for edition in editions if edition.get("md5")])
        for row in self.conn.execute("SELECT sha256 FROM file_sums WHERE md5 IN (SELECT value FROM json_each(?))", (sums,)):
            if row[0] in self.by_sum:
                return self.by_sum[row[0]]
        named = next((self.by_isbn[isbn] for edition in editions for one in edition.get("isbns") or () if (isbn := isbn13(one)) in self.by_isbn), None)
        if named:
            return named
        asked = doors.Work((work["title"],), tuple(filter(None, NAMES.split(work["author"]))), "", "")
        return next((name for name in self.shelf.work(asked) if name in self.books and self.is_the_same(self.books[name].row, work)), None)

    @staticmethod
    def is_the_same(row: sqlite3.Row, work: dict[str, Any]) -> bool:
        tongues = {tongue for one in str(work.get("language") or "").split(",") if (tongue := tongue_of(one))}
        own = tongue_of(row["language"])
        return volume_of(row["title"]) == volume_of(work["title"]) and (not own or not tongues or own in tongues)

    def is_coming(self, work: dict[str, Any]) -> bool:
        return name_of(work) in self.coming or any(edition.get("way") and arrivals.identity(edition["way"])[0] in self.coming for edition in work["editions"])


def fitting(work: dict[str, Any], most: int) -> dict[str, Any]:
    editions = [edition for edition in work.get("editions") or [] if (edition.get("size") or 0) <= most]
    if len(editions) == len(work.get("editions") or []):
        return work
    first = editions[0] if editions else {"state": NOT_AVAILABLE, "reason": "too_large"}
    return {**work, "editions": editions, "state": first["state"], "reason": first["reason"]}


def name_of(work: dict[str, Any]) -> str:
    return "w_" + hashlib.sha256(json.dumps([work["name"], work["author"]], ensure_ascii=False).encode()).hexdigest()[:12]


def keep(conn: sqlite3.Connection, user_id: int, works: list[dict[str, Any]], now: datetime | None = None) -> None:
    at = now or datetime.now(timezone.utc)
    with conn:
        conn.executemany("INSERT OR REPLACE INTO found_works(user_id, id, work, found_at) VALUES(?,?,?,?)", [(user_id, name_of(work), json.dumps(work, ensure_ascii=False), deep_index.stamp(at)) for work in works])
        conn.execute("DELETE FROM found_works WHERE found_at<?", (deep_index.stamp(at - timedelta(days=KEPT_DAYS)),))
        conn.execute("DELETE FROM found_works WHERE user_id=?1 AND id NOT IN (SELECT id FROM found_works WHERE user_id=?1 ORDER BY found_at DESC LIMIT ?2)", (user_id, MOST_KEPT))


def work_named(conn: sqlite3.Connection, user_id: int, name: Any) -> dict[str, Any] | None:
    if not isinstance(name, str) or not WORK_ID.fullmatch(name):
        return None
    row = conn.execute("SELECT work FROM found_works WHERE user_id=? AND id=?", (user_id, name)).fetchone()
    return json.loads(row[0]) if row else None


def is_good(work: dict[str, Any]) -> bool:
    return bool(work["found_by"]) and work["state"] != NOT_AVAILABLE


def from_the_deep_index(context, conn: sqlite3.Connection, user, said: dict[str, Any]) -> list[dict[str, Any]]:
    budget = deep_index.budget(conn, user["id"])
    if not budget["enabled"] or not budget["left"]:
        return []
    words = {"q": said["words"][0]} if said["words"] else {}
    rows: list[dict[str, Any]] = []
    with contextlib.suppress(context.ApiError, deep_index.Refused):
        rows = beyond.find(context, conn, user, "", {**words, "author": said["author"]})
    more, left = [], MOST_BODY - len(json.dumps(said, ensure_ascii=False).encode())
    for row in rows:
        one = {name: row[name][:240] if isinstance(row[name], str) else row[name] for name in MORE if row.get(name)}
        left -= len(json.dumps(one, ensure_ascii=False).encode()) + 2
        if left < 0:
            break
        more.append(one)
    return more


def limits(context, conn: sqlite3.Connection) -> tuple[int, int, dict[str, int]]:
    said = int(context.setting(conn, "upload_max_bytes", context.GiB) or context.GiB), least_seeds(conn), lessons(conn)
    conn.rollback()
    return said


def fresh(context, conn: sqlite3.Connection, user, holdings: Holdings, said: dict[str, Any]) -> list[dict[str, Any]]:
    most, least, failures = limits(context, conn)
    works = [learned(fitting(work, most), failures) for work in ask(context, user, {**said, "least": least, "is_local": True})["works"]]
    found = [work for work in works if work["state"] == READY and work["found_by"] and not holdings.book(work) and not holdings.is_coming(work)]
    conn.rollback()
    return found


def search(context, conn: sqlite3.Connection, user, said: dict[str, Any]) -> tuple[dict[str, Any], list[tuple[dict[str, Any], str | None]]]:
    most, least, failures = limits(context, conn)
    wanted = {**said, "limit": max(SEEN, said["limit"]), "least": least}
    answer = ask(context, user, wanted)
    if user["may_look_beyond"] and sum(map(is_good, answer["works"])) < GOOD:
        more = from_the_deep_index(context, conn, user, said)
        if more:
            with contextlib.suppress(context.ApiError):
                answer = ask(context, user, {**wanted, "more": more})
                answer["asked"] = [*answer["asked"], "deep index"]
    works = [learned(fitting(work, most), failures) for work in answer["works"]][:said["limit"]]
    holdings = Holdings(conn, user)
    found = []
    for work in works:
        book = holdings.book(work)
        found.append(({**work, "state": HERE if book else ON_THE_WAY if holdings.is_coming(work) else work["state"]}, book))
    conn.rollback()
    keep(conn, user["id"], [work for work, book in found if not book])
    return answer, found


def told(work: dict[str, Any], book: dict[str, Any] | None) -> dict[str, Any]:
    title = plain(work["title"], [work["author"]] if work["author"] else [])[0]
    shown = {"title": title, "author": work["author"], **({"year": work["year"]} if work.get("year") else {}), "language": work["language"], "kind": work["kind"], "found_by": work["found_by"], "state": work["state"]}
    if book:
        return {**shown, **book}
    first = work["editions"][0] if work["editions"] else {}
    doi = next((edition["doi"] for edition in work["editions"] if edition.get("doi")), None)
    if work["state"] == NOT_AVAILABLE:
        return {**shown, "reason": REASONS.get(work["reason"], NOBODY), **({"link": f"https://doi.org/{doi}"} if doi else {})}
    return {
        "work": name_of(work), **shown, **({"size_mb": max(0.1, round(first["size"] / 1e6, 1))} if first.get("size") else {}),
        **({"time": TIMES.get((first.get("way") or {}).get("mode"), HOURS) if work["state"] == READY else HOURS} if work["state"] in (READY, UNCERTAIN) else {})}


def note_of(answer: dict[str, Any], works: list) -> str:
    return " ".join(filter(None, ("" if works else NOTHING, SILENT.format(", ".join(answer["silent"])) if answer.get("silent") else "")))
