from __future__ import annotations

import collections
import contextlib
import functools
import hashlib
import http.client
import json
import logging
import math
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Iterator

import doi_form
import home_made
import library_files
import upload_pieces
import vault

STARTED = time.time()
LOG = logging.getLogger("arrivals")

NEWS_MINUTES = 10
JOB_HOURS = 72
MOST_COMING = 100
MOST_TRIES = 4
MOST_ERRORS = 5
MOST_LISTED = 100

THREADS = 5
AT_THE_SERVICE = 4
JOBS_AT_ONCE = 4
LOOK_SECONDS = 0.5
QUEUE_SECONDS = 2.0
PAUSE_SECONDS = 3.0
AGAIN_SECONDS = 20.0
ERROR_SECONDS = 5.0
IDLE_SECONDS = 60.0
CALL_SECONDS = 15.0
ASK_SECONDS = 30.0
FILE_SECONDS = 60.0
SILENCE_SECONDS = 30 * 60.0
SUM_SECONDS = 20.0

ZLIVE_ID = re.compile(r"[0-9]{1,12}:[0-9a-f]{4,64}")
MD5 = re.compile(r"[0-9a-f]{32}")
LANGUAGE = re.compile(r"[a-z]{2,3}(-[A-Za-z]{2,4})?")
UNSEEN = re.compile(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]")

NO_JOB = "0" * 32
CHOOSY, HOME_MADE = "is_choosy", "is_home_made"
MADE_FROM = re.compile(r"([0-9a-f]{64}) ([0-9a-f]{32})")
RUNNING = ("queued", "resolving", "downloading", "verifying", "converting")
BROKEN, BUSY = "broken", "busy"
REFUSALS = {
    "quota_exhausted": "no_downloads_left",
    "client_cap": "no_downloads_left",
    "disabled": "off",
    "invalid_id": "not_found",
    "unknown_book": "not_found",
    "invalid_key": "not_found",
    "not_found": "not_found",
    "unsupported_format": "not_found",
    "too_large": "too_large",
}
VERDICTS = tuple((re.compile(pattern, re.I), verdict) for pattern, verdict in (
    (r"^cancelled$|^the server restarted", BROKEN),
    (r"download is already (in progress|running)|worker is busy", BUSY),
    (r"outcome (is )?uncertain|request was cancelled", "interrupted"),
    (r"allowance is used up|today's live download limit", "no_downloads_left"),
    (r"disabled by the operator", "off"),
    (r"no seeds|waiting for seeds|no unique|no (usable )?open pdf|no pdf matched|missing or ambiguous|doi mismatch|reference is not valid|search for this live book again|does not have a file|does not offer a download", "not_found"),
    (r"larger than the live download limit", "too_large"),
    (r"mismatch|did not pass verification|size does not match|no longer matches|did not yield|file verification|pdfinfo|expected a pdf|incomplete pdf|unreadable scimag|wrong size|converted (epub|file)|calibre (could|did) not", "unreadable"),
))

COMING = (
    "SELECT a.id, a.user_id, a.job_id, a.found LIKE 'zlive:%' AS live FROM arrivals a JOIN users u ON u.id=a.user_id "
    "WHERE a.state='coming' AND u.status='active' ORDER BY a.created_at, a.id"
)
IN_THE_VAULT = (
    "EXISTS (SELECT 1 FROM items i WHERE i.id=a.item_id AND i.deleted_at IS NULL AND ("
    "i.owner_id=a.user_id OR EXISTS (SELECT 1 FROM kept_books k WHERE k.item_id=i.id AND k.user_id=a.user_id)))"
)
SHOWN = (
    f"SELECT a.*, a.state='ready' AND NOT {IN_THE_VAULT} AS is_gone FROM arrivals a WHERE a.user_id=:user AND ("
    f"a.state IN ('coming','failed') OR a.state='ready' AND a.changed_at>:news AND {IN_THE_VAULT} "
    "OR a.changed_at>:since AND EXISTS (SELECT 1 FROM member_jobs m WHERE m.user_id=a.user_id AND m.job_id=a.job_id AND m.hidden=0)"
    ") ORDER BY a.created_at DESC, a.id"
)
STARTED_FOR_THE_VAULT_ALONE = (
    "SELECT u.* FROM member_jobs m JOIN users u ON u.id=m.user_id WHERE m.user_id=? AND m.job_id=? AND m.hidden=1 AND m.started=1 "
    "AND NOT EXISTS (SELECT 1 FROM member_jobs o WHERE o.job_id=m.job_id AND o.user_id<>m.user_id) "
    "AND NOT EXISTS (SELECT 1 FROM arrivals a WHERE a.job_id=m.job_id AND a.state='coming')"
)


def identity(said: Any) -> tuple[str, dict]:
    said = said if isinstance(said, dict) else {}
    mode = said.get("mode")
    name, md5, doi = (str(said.get(key) or "").strip() for key in ("id", "md5", "doi"))
    md5 = md5.lower()
    if mode == "zlive" and ZLIVE_ID.fullmatch(name):
        return f"zlive:{name}", {"mode": mode, "id": name}
    if mode == "manycopies":
        kind = str(said.get("kind") or "")
        key = str(said.get("key") or "").strip()
        patterns = {
            "book": re.compile(r"^libgenrs:[a-z0-9_-]{1,32}:[0-9]{1,12}$"),
            "article": re.compile(r"^PMC[0-9]{4,12}$"),
        }
        if kind in patterns and patterns[kind].fullmatch(key):
            return f"manycopies:{kind}:{key}", {"mode": mode, "kind": kind, "key": key}
    if mode == "file" and MD5.fullmatch(md5) and 0 < len(name) <= 256:
        return f"md5:{md5}", {"mode": mode, "md5": md5, "id": name}
    if mode == "scimag" and MD5.fullmatch(md5):
        return f"md5:{md5}", {"mode": mode, "doi": doi_form.normalize(doi), "md5": md5}
    if mode == "open":
        doi = doi_form.normalize(doi)
        return f"doi:{doi}", {"mode": mode, "doi": doi}
    raise ValueError("Unknown result")


def _plain(value: Any, limit: int) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return ""
    return " ".join(UNSEEN.sub(" ", str(value)).split())[:limit].strip()


def _whole(value: Any, low: int, high: int) -> int | None:
    text = _plain(int(value) if isinstance(value, float) and math.isfinite(value) else value, 20)
    return int(text) if re.fullmatch(r"[0-9]{1,15}", text) and low <= int(text) <= high else None


def _is_isbn(word: str) -> bool:
    digits = [10 if sign == "X" else int(sign) for sign in word]
    if len(word) == 10:
        return sum((10 - place) * digit for place, digit in enumerate(digits)) % 11 == 0
    return word.isdigit() and sum(digit * (3 if place % 2 else 1) for place, digit in enumerate(digits)) % 10 == 0


def _isbn(text: str) -> str | None:
    words = re.findall(r"\b(?:[0-9]{13}|[0-9]{9}[0-9X])\b", text.replace("-", "").upper())
    return next((word for word in sorted(words, key=len, reverse=True) if _is_isbn(word)), None)


def details_of(said: Any, result: dict) -> dict:
    said = said if isinstance(said, dict) else {}
    authors = said.get("authors")
    if isinstance(authors, str):
        authors = authors.split(";")
    names = [_plain(name, 300) for name in authors] if isinstance(authors, list) else []
    language = _plain(said.get("language"), 20)
    doi = None
    with contextlib.suppress(ValueError):
        doi = doi_form.normalize(_plain(said.get("doi"), 600) or result.get("doi", ""))
    kind = said.get("kind")
    found = {
        "title": _plain(said.get("title"), 1000),
        "authors": [name for name in names if name][:100],
        "year": _whole(said.get("year"), 1000, 2100),
        "publisher": _plain(said.get("publisher"), 300),
        "journal": _plain(said.get("journal"), 300),
        "isbn": _isbn(_plain(said.get("isbn"), 400)),
        "language": language if LANGUAGE.fullmatch(language) else None,
        "doi": doi,
        "size": _whole(said.get("size"), 1, 10**15),
        "kind": kind if kind in ("book", "journal") else "journal" if result["mode"] in ("open", "scimag") else "book",
    }
    return {name: value for name, value in found.items() if value}


def hue_of(found: str) -> float:
    return vault.colour(hashlib.sha256(found.encode("utf-8")).hexdigest())


def _holders(conn: sqlite3.Connection, found: str) -> list[sqlite3.Row]:
    kind, _, name = found.partition(":")
    return library_files.holders(conn, found=found, md5s=[name] if kind == "md5" else [])


def _own(conn: sqlite3.Connection, user_id: int, column: str, value: str) -> sqlite3.Row | None:
    return conn.execute(f"SELECT * FROM arrivals WHERE user_id=? AND {column}=? ORDER BY created_at DESC", (user_id, value)).fetchone()


def _no_room(api, conn: sqlite3.Connection, user_id: int, found: str, size: int) -> str | None:
    waiting = conn.execute(
        "SELECT COALESCE(SUM(json_extract(details,'$.size')),0) FROM arrivals WHERE user_id=? AND state='coming' AND found<>?", (user_id, found),
    ).fetchone()[0]
    try:
        vault.check_room(api, conn, user_id, size, waiting)
    except vault.Refused as refused:
        return refused.reason
    return None


def ask(api, conn: sqlite3.Connection, user, said: dict, job_id: str | None = None, is_choosy: bool = False) -> sqlite3.Row:
    named = {"job": "job_id", "arrival": "id"}
    name = next((name for name in named if name in said), None)
    if name is None:
        try:
            found, result = identity(said.get("result"))
        except ValueError:
            raise api.ApiError(400, "invalid_request", "This result is not known.") from None
        details = details_of(said.get("details"), result)
    with vault.writing(conn):
        earlier = _own(conn, user["id"], named[name], str(said[name])) if name else _own(conn, user["id"], "found", found)
        if name:
            if earlier is None:
                raise api.ApiError(404, "not_found", "Nothing here.")
            found, result, details = earlier["found"], json.loads(earlier["result"]), json.loads(earlier["details"])
        elif earlier:
            details = {**json.loads(earlier["details"]), **details}
        details = {name: value for name, value in details.items() if name not in (CHOOSY, HOME_MADE)} | ({CHOOSY: True} if is_choosy else {})
        if earlier is None or not _still_there(api, conn, user, earlier):
            _begin(api, conn, user["id"], found, result, details, earlier, by_name=name is not None, job_id=job_id)
        elif not is_choosy:
            conn.execute("UPDATE arrivals SET details=json_remove(details,?) WHERE id=? AND state='coming'", (f"$.{CHOOSY}", earlier["id"]))
        return _own(conn, user["id"], "found", found)


def _still_there(api, conn: sqlite3.Connection, user, row: sqlite3.Row) -> bool:
    if row["state"] != "ready":
        return row["state"] == "coming"
    item = conn.execute("SELECT * FROM items WHERE id=?", (row["item_id"],)).fetchone()
    is_own = item["owner_id"] == user["id"]
    if item["deleted_at"] is None and (is_own or vault.reference(conn, user["id"], item["id"])):
        return True
    kept = vault.kept_instead(conn, item["id"]) if is_own else None
    if kept:
        conn.execute("UPDATE arrivals SET item_id=?, changed_at=? WHERE id=?", (kept["id"], api.now_iso(), row["id"]))
        return True
    if is_own and vault.restorable(api, user, item):
        vault.restore(api, conn, user["id"], item["id"])
    elif not is_own and item["visibility"] == "public":
        vault.refer(api, conn, user["id"], item["id"])
    else:
        return False
    conn.execute("UPDATE arrivals SET changed_at=? WHERE id=?", (api.now_iso(), row["id"]))
    return True


def _begin(api, conn, user_id: int, found: str, result: dict, details: dict, earlier: sqlite3.Row | None, by_name: bool, job_id: str | None = None) -> None:
    if conn.execute("SELECT COUNT(*) FROM arrivals WHERE user_id=? AND state='coming'", (user_id,)).fetchone()[0] >= MOST_COMING:
        raise api.ApiError(429, "too_many", "Too many books are on their way. Wait until some of them are there.")
    is_public = any(item["visibility"] == "public" for item in _holders(conn, found))
    error = None if is_public else _no_room(api, conn, user_id, found, details.get("size", 1))
    state = earlier["state"] if earlier else None
    job_id = earlier["job_id"] if earlier else job_id
    stamp = api.now_iso()
    conn.execute("DELETE FROM arrivals WHERE user_id=? AND found=?", (user_id, found))
    vault.put(conn, "arrivals", {
        "id": earlier["id"] if state in ("offered", "failed") else str(uuid.uuid4()),
        "user_id": user_id, "found": found,
        "result": json.dumps(result, ensure_ascii=False), "details": json.dumps(details, ensure_ascii=False),
        "state": "failed" if error else "coming", "error": error,
        "job_id": job_id, "tries": int(bool(job_id)),
        "spent": int(by_name and state != "failed"), "sent_at": earlier["sent_at"] if earlier else None,
        "created_at": earlier["created_at"] if state == "failed" else stamp, "changed_at": stamp,
    })


def drop(api, conn: sqlite3.Connection, user_id: int, arrival_id: str) -> str | None:
    with vault.writing(conn):
        row = _own(conn, user_id, "id", arrival_id)
        if row is None or row["state"] == "ready":
            return None
        if conn.execute("SELECT 1 FROM member_jobs WHERE user_id=? AND job_id=? AND hidden=0", (user_id, row["job_id"])).fetchone():
            conn.execute("UPDATE arrivals SET state='offered', error=NULL, changed_at=? WHERE id=?", (api.now_iso(), arrival_id))
        else:
            conn.execute("DELETE FROM arrivals WHERE id=?", (arrival_id,))
        return row["job_id"]


def note_job(conn: sqlite3.Connection, user_id: int, job_id: str, *, hidden: bool, started: bool) -> None:
    conn.execute(
        "INSERT INTO member_jobs(user_id,job_id,hidden,started) VALUES(?,?,?,?) ON CONFLICT(user_id,job_id) "
        "DO UPDATE SET hidden=MIN(hidden,excluded.hidden), started=MAX(started,excluded.started)", (user_id, job_id, int(hidden), int(started)),
    )


def _is_noted(conn: sqlite3.Connection, user_id: int, job_id: str, hidden: int = 0) -> bool:
    return conn.execute("SELECT 1 FROM member_jobs WHERE user_id=? AND job_id=? AND hidden>=?", (user_id, job_id, hidden)).fetchone() is not None


def offer(api, conn: sqlite3.Connection, user_id: int, asked: dict, said: Any, job: dict) -> None:
    found, result = identity({**asked, "id": asked.get("id") or asked.get("source_id")})
    details = details_of({**asked, **said} if isinstance(said, dict) else asked, result)
    stamp = api.now_iso()
    with vault.writing(conn):
        note_job(conn, user_id, job["id"], hidden=False, started=False)
        conn.execute(
            "INSERT INTO arrivals(id,user_id,found,result,details,state,job_id,created_at,changed_at) VALUES(?,?,?,?,?,'offered',?,?,?) "
            "ON CONFLICT(user_id,found) DO UPDATE SET result=excluded.result, job_id=excluded.job_id, spent=1, sent_at=NULL, error=NULL, "
            "state=CASE state WHEN 'failed' THEN 'offered' ELSE state END, changed_at=CASE state WHEN 'coming' THEN changed_at ELSE excluded.changed_at END",
            (str(uuid.uuid4()), user_id, found, json.dumps(result, ensure_ascii=False), json.dumps(details, ensure_ascii=False), job["id"], stamp, stamp),
        )


def cancelled(conn: sqlite3.Connection, user_id: int, job_id: str) -> bool:
    with vault.writing(conn):
        conn.execute("DELETE FROM arrivals WHERE user_id=? AND job_id=? AND state IN ('offered','coming')", (user_id, job_id))
        is_wanted = conn.execute("SELECT 1 FROM arrivals WHERE user_id<>? AND job_id=? AND state<>'failed'", (user_id, job_id)).fetchone() is not None
        return is_wanted and conn.execute("UPDATE member_jobs SET hidden=1 WHERE user_id=? AND job_id=?", (user_id, job_id)).rowcount > 0


def cleared(conn: sqlite3.Connection, user_id: int, job_ids: Iterable[str]) -> None:
    with vault.writing(conn):
        for job_id in job_ids:
            conn.execute("DELETE FROM arrivals WHERE user_id=? AND job_id=? AND state='offered'", (user_id, job_id))
            conn.execute("DELETE FROM member_jobs WHERE user_id=? AND job_id=? AND hidden=0", (user_id, job_id))


def clearable(conn: sqlite3.Connection, user_id: int, job_ids: list[str]) -> list[str]:
    needed = {row["job_id"] for row in conn.execute("SELECT job_id FROM arrivals WHERE user_id=? AND state='coming'", (user_id,))}
    return [job_id for job_id in job_ids if job_id not in needed] or [NO_JOB]


def has_hidden_jobs(conn: sqlite3.Connection, user_id: int) -> bool:
    return conn.execute("SELECT 1 FROM member_jobs WHERE user_id=? AND hidden=1 LIMIT 1", (user_id,)).fetchone() is not None


def without_hidden(conn: sqlite3.Connection, user_id: int, jobs: list) -> list:
    return [job for job in jobs if not _is_noted(conn, user_id, job["id"], hidden=1)]


def shown(api, row: sqlite3.Row, share: float | None = None) -> dict:
    details = json.loads(row["details"])
    return {
        "id": row["id"], "found": row["found"], "state": row["state"], "kind": details["kind"],
        "title": details.get("title", ""), "authors": details.get("authors", []), "coverHue": hue_of(row["found"]),
        "share": share, "error": row["error"], "jobId": row["job_id"], "itemId": row["item_id"], "createdAt": api.ms(row["created_at"]) or 0,
    }


def section(api, conn: sqlite3.Connection, user_id: int, share_of: Callable[[str], float | None]) -> list[dict]:
    since = {"news": api.moment(-NEWS_MINUTES * 60_000), "since": api.moment(-JOB_HOURS * 3_600_000)}
    return [
        shown(api, row, share_of(row["id"]) if row["state"] == "coming" else None) if not row["is_gone"]
        else {**shown(api, row), "state": "offered", "itemId": None}
        for row in conn.execute(SHOWN, {"user": user_id, **since})
    ]


class Dropped(Exception):
    pass


class Stopped(Exception):
    pass


class Away(Exception):
    pass


class Wait(Exception):
    def __init__(self, seconds: float):
        super().__init__(seconds)
        self.seconds = seconds


class JobService:
    def __init__(self, api):
        self.api = api
        self.silent_since: float | None = None
        self.silent_until = 0.0

    def away(self) -> Away:
        now = time.monotonic()
        self.silent_since = self.silent_since or now
        self.silent_until = now + PAUSE_SECONDS
        return Away()

    def silence(self) -> float:
        return time.monotonic() - (self.silent_since or time.monotonic())

    def open(self, client: str, method: str, path: str, body: dict | None = None, seconds: float | None = None, more: dict[str, str] | None = None):
        origin = self.api.LEGACY_ORIGIN
        headers = {"Host": urllib.parse.urlsplit(origin).netloc, "Origin": origin, "X-Swarmholler-Client": client, **(more or {})}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, separators=(",", ":")).encode("utf-8")
        try:
            request = urllib.request.Request(origin.rstrip("/") + path, data, headers, method=method)
            return urllib.request.urlopen(request, timeout=seconds or CALL_SECONDS)
        except urllib.error.HTTPError as answer:
            return answer
        except (OSError, http.client.HTTPException) as error:
            raise self.away() from error

    def call(self, client: str, method: str, path: str, body: dict | None = None, seconds: float | None = None, more: dict[str, str] | None = None) -> tuple[int, dict]:
        with self.open(client, method, path, body, seconds, more) as answer:
            try:
                payload = json.loads(answer.read())
            except (OSError, http.client.HTTPException, ValueError) as error:
                raise self.away() from error
        if not isinstance(payload, dict) or answer.status >= 500 and not refusal_code(payload):
            raise self.away()
        self.silent_since, self.silent_until = None, 0.0
        return answer.status, payload


def refusal_code(payload: dict) -> str | None:
    error = payload.get("error")
    return str(error.get("code") or "") or None if isinstance(error, dict) else None


@dataclass
class Way:
    begun: bool = False
    busy: bool = False
    after: float = 0.0
    errors: int = 0
    share: float | None = None
    left: int | None = None
    silent_since: float | None = None


class Follower:
    def __init__(self, api):
        self.api = api
        self.service = JobService(api)
        self._bell = threading.Condition()
        self._stopped = threading.Event()
        self._threads: list[threading.Thread] = []
        self._ways: dict[str, Way] = {}
        self._full: dict[int, float] = {}
        self._cancels: set[tuple[int, str]] = set()
        self._is_untidy = True
        self._has_no_sums = True
        self._unreadable: set[str] = set()

    def start(self) -> None:
        self._spawn(self._lead)

    def stop(self, seconds: float = 5.0) -> None:
        self._stopped.set()
        self.wake()
        deadline = time.monotonic() + seconds
        for thread in self._threads:
            thread.join(max(0.0, deadline - time.monotonic()))

    def wake(self) -> None:
        with self._bell:
            self._bell.notify_all()

    def cancel(self, user_id: int, job_id: str) -> None:
        with self._bell:
            self._cancels.add((user_id, job_id))
            self._bell.notify_all()

    def tidy(self) -> None:
        with self._bell:
            self._is_untidy = True
            self._bell.notify_all()

    def share_of(self, arrival_id: str) -> float | None:
        way = self._ways.get(arrival_id)
        return way.share if way else None

    def progress_of(self, arrival_id: str) -> tuple[float | None, int | None]:
        way = self._ways.get(arrival_id)
        return (way.share, way.left) if way else (None, None)

    def _spawn(self, work: Callable[[], None]) -> None:
        thread = threading.Thread(target=work, name="arrivals", daemon=True)
        self._threads.append(thread)
        thread.start()

    def _lead(self) -> None:
        try:
            with contextlib.closing(self.api.db()) as conn:
                vault.sweep(self.api, conn, STARTED)
                upload_pieces.sweep(self.api, conn)
                conn.execute("DELETE FROM arrivals WHERE state='offered' AND changed_at<=?", (self.api.moment(-JOB_HOURS * 3_600_000),))
                conn.commit()
        except Exception:
            LOG.warning("Left files were not removed", exc_info=True)
        for _ in range(THREADS - 1):
            self._spawn(self._work)
        self._work()

    def _work(self) -> None:
        while not self._stopped.is_set():
            try:
                task = self._take()
                if task:
                    task()
            except Exception:
                LOG.warning("An arrival could not be followed", exc_info=True)
                self._stopped.wait(PAUSE_SECONDS)

    def _take(self) -> Callable[[], None] | None:
        with self._bell:
            while not self._stopped.is_set():
                if self._cancels:
                    return functools.partial(self._cancel, *self._cancels.pop())
                if self._is_untidy:
                    self._is_untidy = False
                    return self._tidy
                due, arrival_id = self._next()
                pause = due - time.monotonic()
                if arrival_id and pause <= 0:
                    way = self._ways[arrival_id]
                    way.busy = True
                    return functools.partial(self._follow, arrival_id, way)
                if self._has_no_sums:
                    self._has_no_sums = False
                    return self._note_sums
                self._bell.wait(min(pause, IDLE_SECONDS) if arrival_id else IDLE_SECONDS)
        return None

    def _next(self) -> tuple[float, str | None]:
        with contextlib.closing(self.api.db()) as conn:
            rows = conn.execute(COMING).fetchall()
        coming = {row["id"] for row in rows}
        self._ways = {arrival_id: way for arrival_id, way in self._ways.items() if way.busy or arrival_id in coming}
        at_the_service = sum(way.busy and way.begun for way in self._ways.values())
        full = at_the_service >= (AT_THE_SERVICE if self.service.silent_since is None else 1)
        jobs = collections.Counter(
            (row["user_id"], row["live"]) for row in rows if row["job_id"] or (way := self._ways.get(row["id"])) and way.busy and way.begun
        )
        waiting = []
        for place, row in enumerate(rows):
            way = self._ways.setdefault(row["id"], Way())
            has_place = row["job_id"] or jobs[row["user_id"], row["live"]] < JOBS_AT_ONCE
            if way.busy or way.begun and (full or not has_place):
                continue
            due = way.after
            if way.begun:
                due = max(due, self.service.silent_until, 0.0 if row["job_id"] else self._full.get(row["user_id"], 0.0))
            waiting.append((due, place, row["id"]))
        due, _, arrival_id = min(waiting, default=(0.0, 0, None))
        return due, arrival_id

    def _follow(self, arrival_id: str, way: Way) -> None:
        pause: float | None = PAUSE_SECONDS
        try:
            with contextlib.closing(self.api.db()) as conn:
                pause = self._step(conn, arrival_id, way)
        finally:
            with self._bell:
                way.busy = False
                if pause is None:
                    self._ways.pop(arrival_id, None)
                else:
                    way.after = time.monotonic() + pause
                self._bell.notify_all()

    def _step(self, conn: sqlite3.Connection, arrival_id: str, way: Way) -> float | None:
        row = conn.execute("SELECT * FROM arrivals WHERE id=? AND state='coming'", (arrival_id,)).fetchone()
        if row is None:
            return None
        user = conn.execute("SELECT * FROM users WHERE id=?", (row["user_id"],)).fetchone()
        try:
            if way.begun:
                pause = self._at_the_service(conn, user, row, way)
                way.silent_since = None
                return pause
            if self._from_the_library(conn, user, row):
                return None
            way.begun = True
            return 0.0
        except (Dropped, Stopped):
            return None
        except Wait as wait:
            way.silent_since = None
            return wait.seconds
        except Away:
            way.silent_since = way.silent_since or time.monotonic()
            pause = self._nobody_answers(conn)
            return pause if time.monotonic() - way.silent_since < SILENCE_SECONDS else self._fail(conn, row, "unavailable")
        except vault.Refused as refused:
            return self._fail(conn, row, refused.reason)
        except Exception:
            way.errors += 1
            LOG.warning("A step of an arrival failed", exc_info=True)
            return ERROR_SECONDS * way.errors if way.errors < MOST_ERRORS else self._fail(conn, row, "unavailable")

    def _change(self, conn: sqlite3.Connection, row: sqlite3.Row, **values) -> None:
        with vault.writing(conn):
            self._still_wanted(conn, row, values)

    def _still_wanted(self, conn: sqlite3.Connection, row: sqlite3.Row, values: dict[str, Any]) -> None:
        if self._stopped.is_set():
            raise Stopped
        names = ", ".join(f"{name}=?" for name in values)
        if not conn.execute(f"UPDATE arrivals SET {names} WHERE id=? AND state='coming'", (*values.values(), row["id"])).rowcount:
            raise Dropped

    def _fail(self, conn: sqlite3.Connection, row: sqlite3.Row, error: str, **values) -> None:
        with contextlib.suppress(Dropped, Stopped):
            self._change(conn, row, state="failed", error=error, changed_at=self.api.now_iso(), **values)
            LOG.info("Arrival %s ended: %s", row["id"], error)

    def _nobody_answers(self, conn: sqlite3.Connection) -> float:
        if self.service.silence() >= SILENCE_SECONDS:
            with vault.writing(conn):
                conn.execute(
                    "UPDATE arrivals SET state='failed', error='unavailable', changed_at=? WHERE state='coming' AND changed_at<=?",
                    (self.api.now_iso(), self.api.moment(-int(SILENCE_SECONDS * 1000))),
                )
        return PAUSE_SECONDS

    def _arrived(self, row: sqlite3.Row, origin: re.Match | None = None) -> vault.Done:
        def done(conn: sqlite3.Connection, item_id: str) -> None:
            if origin:
                vault.note_origin(conn, origin[1], origin[2], item_id)
            self._still_wanted(conn, row, {"state": "ready", "item_id": item_id, "error": None, "sent_at": None, "changed_at": self.api.now_iso()})
        return done

    def _from_the_library(self, conn: sqlite3.Connection, user, row: sqlite3.Row) -> bool:
        for item in _holders(conn, row["found"]):
            with contextlib.suppress(OSError, self.api.ApiError):
                if item["visibility"] == "public" or item["owner_id"] == user["id"]:
                    vault.keep(self.api, conn, user, item["id"], self._arrived(row))
                else:
                    details = json.loads(row["details"])
                    name = self._file_name(details, f"book.{item['extension']}")
                    vault.share(self.api, conn, user, row["id"], item, name, self._first_values(row, details, name), self._arrived(row))
                return True
        return False

    def _at_the_service(self, conn: sqlite3.Connection, user, row: sqlite3.Row, way: Way) -> float | None:
        client = self.api.legacy_client_id(user)
        if not row["job_id"]:
            self._request(conn, user, client, row)
            return 0.0
        status, answer = self.service.call(client, "GET", f"/api/jobs/{row['job_id']}")
        job = answer.get("job")
        if status != 404 and not isinstance(job, dict):
            raise self.service.away()
        state = job["status"] if status != 404 else None
        if state in RUNNING:
            progress = job.get("progress")
            if isinstance(progress, (int, float)) and progress > 0:
                way.share = max(way.share or 0.0, min(round(progress / 100, 2), 1.0))
            left = job.get("eta_seconds")
            way.left = left if state == "downloading" and isinstance(left, int) else None
            return QUEUE_SECONDS if state == "queued" else LOOK_SECONDS
        if state in ("ready", "failed"):
            self.api.audit_live_jobs(user["id"], {"jobs": [job]})
        if state == "failed":
            return self._job_failed(conn, row, str(job.get("error") or ""))
        if state == "ready" and job.get("available") and self._keep(conn, user, client, row, job):
            return None
        self._once_more(conn, row)
        return 0.0

    def _job_failed(self, conn: sqlite3.Connection, row: sqlite3.Row, error: str) -> float | None:
        verdict = next((verdict for pattern, verdict in VERDICTS if pattern.search(error)), "unavailable")
        if verdict == BUSY:
            self._change(conn, row, job_id=None, spent=0, tries=max(row["tries"] - 1, 0))
            return PAUSE_SECONDS
        if verdict == BROKEN:
            self._once_more(conn, row)
            return 0.0
        if verdict == "unavailable" and row["found"].startswith("manycopies:") and row["tries"] < MOST_TRIES:
            self._change(conn, row, job_id=None)
            return AGAIN_SECONDS * row["tries"]
        return self._fail(conn, row, verdict, job_id=None)

    def _once_more(self, conn: sqlite3.Connection, row: sqlite3.Row) -> None:
        if row["tries"] >= MOST_TRIES or row["spent"] and row["found"].startswith("zlive:"):
            raise vault.Refused("interrupted")
        self._change(conn, row, job_id=None)

    def _request(self, conn: sqlite3.Connection, user, client: str, row: sqlite3.Row) -> None:
        full = self._full.get(user["id"], 0.0) - time.monotonic()
        if full > 0:
            raise Wait(full)
        result, details = json.loads(row["result"]), json.loads(row["details"])
        costs = result["mode"] == "zlive"
        is_live = costs or result["mode"] == "manycopies"
        sent = row["sent_at"] or time.time()
        asked = self.api.job_request(client, self.api.live_limit_of(conn, user), {
            **result, "title": details.get("title", ""), "authors": "; ".join(details.get("authors", [])), **({"confirm": True} if is_live else {}),
        })
        answer = {"job": self._unheard(conn, user, client, row["found"], sent) if row["sent_at"] else None}
        if not answer["job"]:
            vault.check_room(self.api, conn, user["id"], details.get("size", 1))
            if costs and not row["sent_at"]:
                self._change(conn, row, spent=1, sent_at=sent)
            status, answer = self.service.call(client, "POST", "/api/jobs", asked, ASK_SECONDS)
            if status >= 300 or not isinstance(answer.get("job"), dict):
                self._refused(user["id"], status, answer)
        if is_live:
            self.api.audit_live_request(user["id"], asked, answer)
        job = answer["job"]
        started = float(job.get("created_at") or 0) >= sent - 1
        with vault.writing(conn):
            note_job(conn, user["id"], job["id"], hidden=True, started=started)
            wanted = conn.execute(
                "UPDATE arrivals SET job_id=?, tries=tries+1, spent=?, sent_at=NULL WHERE id=? AND state='coming'",
                (job["id"], int(costs and started), row["id"]),
            ).rowcount
        if not wanted:
            self.cancel(user["id"], job["id"])
            raise Dropped

    def _refused(self, user_id: int, status: int, answer: dict) -> None:
        code = refusal_code(answer)
        if code in REFUSALS:
            raise vault.Refused(REFUSALS[code])
        if status in (409, 429):
            self._full[user_id] = time.monotonic() + PAUSE_SECONDS
            raise Wait(PAUSE_SECONDS)
        raise vault.Refused("not_found" if status == 400 else "unavailable")

    def _unheard(self, conn: sqlite3.Connection, user, client: str, found: str, sent: float) -> dict | None:
        status, answer = self.service.call(client, "GET", f"/api/jobs?limit={MOST_LISTED}")
        jobs = answer.get("jobs")
        if status != 200 or not isinstance(jobs, list):
            raise self.service.away()
        return next((
            job for job in jobs
            if job.get("result") == found and float(job.get("created_at") or 0) >= sent - 1 and not _is_noted(conn, user["id"], job["id"])
        ), None)

    def _keep(self, conn: sqlite3.Connection, user, client: str, row: sqlite3.Row, job: dict) -> bool:
        details = json.loads(row["details"])
        with vault.arriving(self.api, row["id"]) as path:
            with self.service.open(client, "GET", f"/api/jobs/{job['id']}/file", seconds=FILE_SECONDS) as answer:
                if answer.status in (404, 409, 410):
                    return False
                size = int(answer.headers.get("Content-Length") or 0)
                if answer.status != 200 or size <= 0:
                    raise OSError(f"The file was answered with {answer.status}")
                origin = MADE_FROM.fullmatch(answer.headers.get("X-Made-From") or "")
                vault.check_room(self.api, conn, user["id"], size)
                file = vault.write(path, self._blocks(answer))
            if file.size != size:
                raise OSError("The file did not arrive in full")
            name = self._file_name(details, str(job.get("filename") or ""))
            if details.get(CHOOSY) and home_made.is_home_made(path, self.api.ext_of(name)) and self._is_choosy(conn, row):
                self._fail(conn, row, "unreadable", details=json.dumps({**details, HOME_MADE: True}, ensure_ascii=False))
                return True
            vault.store(self.api, conn, user, row["id"], file, name, self._first_values(row, details, name), by="arrival", done=self._arrived(row, origin))
        return True

    def _is_choosy(self, conn: sqlite3.Connection, row: sqlite3.Row) -> bool:
        said = conn.execute("SELECT json_extract(details,?) FROM arrivals WHERE id=?", (f"$.{CHOOSY}", row["id"])).fetchone()
        return bool(said and said[0])

    def _blocks(self, answer) -> Iterator[bytes]:
        while block := answer.read(vault.BLOCK_BYTES):
            if self._stopped.is_set():
                raise Stopped
            yield block

    def _file_name(self, details: dict, given: str) -> str:
        extension = {"djv": "djvu"}.get(self.api.ext_of(given), self.api.ext_of(given))
        spoken = re.sub(r"[\\/]", "_", " - ".join([*details.get("authors", [])[:1], details.get("title", "")]))
        if not details.get("title") or not extension:
            return self.api.clean_filename(given)
        return self.api.clean_filename(f"{spoken[:180].strip(' .')}.{extension}")

    def _first_values(self, row: sqlite3.Row, details: dict, name: str) -> dict[str, Any]:
        extension = self.api.ext_of(name)
        kind = details["kind"] if extension in self.api.ALLOWED_EXT[details["kind"]] else "book"
        return {
            **{field: details[field] for field in ("year", "publisher", "isbn", "language", "doi") if field in details},
            **({"journal_name": details["journal"]} if kind == "journal" and "journal" in details else {}),
            "kind": kind, "title": details.get("title") or self.api.title_from_filename(name),
            "authors": json.dumps(details.get("authors", []), ensure_ascii=False), "extra": json.dumps({"hue": hue_of(row["found"])}),
        }

    def _note_sums(self) -> None:
        end = time.monotonic() + SUM_SECONDS
        with contextlib.closing(self.api.db()) as conn:
            has_more = vault.note_sums(self.api, conn, self._unreadable, lambda: self._stopped.is_set() or time.monotonic() >= end)
        with self._bell:
            self._has_no_sums = has_more
            self._bell.notify_all()

    def _tidy(self) -> None:
        with contextlib.closing(self.api.db()) as conn:
            vault.tidy(self.api, conn)

    def _cancel(self, user_id: int, job_id: str) -> None:
        with contextlib.closing(self.api.db()) as conn:
            user = conn.execute(STARTED_FOR_THE_VAULT_ALONE, (user_id, job_id)).fetchone()
        if user:
            with contextlib.suppress(Away):
                self.service.call(self.api.legacy_client_id(user), "DELETE", f"/api/jobs/{job_id}")
