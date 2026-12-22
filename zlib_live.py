"""Safe, cache-first integration with the heartleo/zlib CLI.

The module deliberately owns no local catalogue or job-store schema.  It wraps the
third-party CLI behind a small, typed boundary and keeps only disposable metadata
in a separate SQLite database.  All feature flags default to disabled.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import queue
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
import unicodedata
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional

import zlib_accounts

LOG = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parent

# Phase 0 capture (2026-12-21). Keep this in exactly one constant so a future
# upstream shape change can be tightened without scattering validation rules.
BOOK_ID_PATTERN = r"^[0-9]{1,12}:[0-9a-f]{4,64}$"
BOOK_ID_RE = re.compile(BOOK_ID_PATTERN)
MAX_QUERY_LENGTH = 512
MAX_SEARCH_OUTPUT = 8 * 1024 * 1024
SEARCH_PAGE_SIZE = 20
MAX_STDERR = 128 * 1024
MAX_DOWNLOAD_SIZE = 2 * 1024 * 1024 * 1024
ALLOWED_EXTENSIONS = {"epub", "pdf", "mobi", "azw3", "azw", "fb2", "fb2.zip", "djvu", "txt"}
LEGACY_EXTENSIONS = {"mobi", "azw", "azw3", "azw", "fb2", "fb2.zip"}


class LiveError(RuntimeError):
    """Typed error surfaced by the live adapter and HTTP layer."""

    def __init__(self, code: str, message: str | None = None, *, retry_after: int | None = None):
        self.code = str(code)
        self.retry_after = retry_after
        self.message = message or member_message(self.code)
        super().__init__(self.message)


class LiveDisabled(LiveError):
    def __init__(self):
        super().__init__("disabled")


class DownloadBusy(LiveError):
    def __init__(self):
        super().__init__("busy")


class RunResult(tuple):
    """Tuple-compatible subprocess result with timeout/cancel metadata."""

    __slots__ = ()

    def __new__(cls, code, stdout, stderr, *, timed_out=False, cancelled=False):
        # A tuple subclass cannot carry instance attributes.  The two optional
        # flags are accepted for callers using the documented constructor shape;
        # timeout/cancel state is represented by the stable sentinel exit codes.
        if timed_out:
            code = None
        elif cancelled:
            code = 130
        return super().__new__(cls, (code, stdout, stderr))

    @property
    def timed_out(self):
        return self[0] is None

    @property
    def cancelled(self):
        return self[0] == 130


# Exit code taxonomy is intentionally numeric.  Never inspect upstream text to
# decide whether a call was signed out or a network failure.
EXIT_CLASSES = {
    0: "ok",
    1: "upstream",
    2: "usage",
    3: "signed_out",
    4: "network",
    5: "saved_delivery_failed",
    130: "cancelled",
}


def classify_exit(code: int | None, *, bad_output: bool = False) -> str:
    if bad_output:
        return "bad_output"
    if code is None:
        return "timeout"
    return EXIT_CLASSES.get(int(code), "upstream")


def member_message(code: str) -> str:
    return {
        "disabled": "Live search is disabled by the operator.",
        "not_installed": "The live source is unavailable on this library host.",
        "usage": "The live source could not accept this request.",
        "signed_out": "The live source needs the operator to sign in.",
        "network": "The live source could not be reached. Try again later.",
        "upstream": "The live source returned an error. Try again later.",
        "saved_delivery_failed": "The live source saved the book but reported a delivery error.",
        "cancelled": "The live source request was cancelled.",
        "timeout": "The live source took too long to respond.",
        "bad_output": "The live source returned an unreadable response.",
        "rate_limited": "Live search is temporarily limited. Try again later.",
        "circuit_open": "The live source is temporarily unavailable. Cached results may still be used.",
        "quota_exhausted": "Today's live download allowance is used up.",
        "busy": "A live download is already in progress.",
        "client_cap": "This device has reached today's live download limit.",
        "invalid_id": "That live book reference is not valid.",
        "confirm_required": "Confirm the live download before continuing.",
        "protocol_mismatch": "The live source response changed unexpectedly.",
        "unknown_book": "Search for this live book again before downloading it.",
        "download_failed": "The live download did not complete.",
        "ambiguous": "The live download outcome is uncertain. It was not retried automatically.",
        "verification_failed": "The live download failed file verification.",
    }.get(code, "The live source is temporarily unavailable.")


def redact_text(value: Any, limit: int = 1000) -> str:
    """Remove URL/host/path/email-like data before it can reach a member/log."""
    text = str(value or "")
    # URLs first, then email, Windows/UNC and Unix paths, IPs, and common host
    # names.  This is deliberately conservative: an extra [redacted] is safer
    # than leaking a mirror or signed URL in a browser-facing error.
    patterns = (
        (r"(?i)\b(?:https?|ftp)://[^\s\"'<>]+", "[redacted-url]"),
        (r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", "[redacted-email]"),
        (r"(?i)(?:[A-Z]:\\|\\\\)[^\s\"'<>]+", "[redacted-path]"),
        (r"(?<![\w])/(?:[^\s/]+/)+[^\s]*", "[redacted-path]"),
        (r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b", "[redacted-host]"),
        (r"(?i)\b[\w.-]+\.(?:com|net|org|io|xyz|ru|to|cc|me)(?::\d+)?\b", "[redacted-host]"),
    )
    for pattern, replacement in patterns:
        text = re.sub(pattern, replacement, text)
    text = "".join(ch if ch in "\n\r\t" or ord(ch) >= 32 else " " for ch in text)
    return text[-limit:]


def _clean_text(value: Any, limit: int = 1000) -> str | None:
    if value is None:
        return None
    text = str(value)
    text = "".join(ch if ch in "\n\t" or ord(ch) >= 32 else " " for ch in text)
    text = " ".join(text.split())
    return text[:limit] or None


def normalize_query(value: Any) -> str:
    query = unicodedata.normalize("NFKC", str(value or "")).strip()
    query = " ".join(query.split())
    if not query:
        raise ValueError("A search query is required")
    if len(query) > MAX_QUERY_LENGTH:
        raise ValueError("Search query is too long")
    if any(ord(ch) < 32 for ch in query):
        raise ValueError("Search query contains unsupported control characters")
    if query.startswith("-"):
        raise ValueError("Search query cannot start with an option")
    return query


def validate_book_id(value: Any) -> str:
    book_id = str(value or "").strip()
    if not BOOK_ID_RE.fullmatch(book_id):
        raise ValueError("invalid_id")
    return book_id


def _number(value: Any, *, integer: bool = False) -> int | float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number):
        return None
    if integer:
        return int(number)
    return number


def parse_size(value: Any) -> tuple[int | None, str | None]:
    if value is None or value == "":
        return None, None
    if isinstance(value, bool):
        return None, str(value)
    if isinstance(value, (int, float)):
        number = _number(value, integer=True)
        return (max(0, number) if number is not None else None), str(value)
    text = _clean_text(value, 64)
    if not text:
        return None, None
    compact = text.replace(",", "")
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*(B|KB|MB|GB|TB)", compact, re.I)
    if not match:
        return None, text
    multiplier = {"B": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3, "TB": 1024**4}[match[2].upper()]
    try:
        size = int(float(match[1]) * multiplier)
    except (ValueError, OverflowError):
        return None, text
    return (size if size >= 0 else None), text


class LiveBook(dict):
    """Dict-shaped normalised book; attribute access is provided for adapters."""

    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc


def normalize_book(raw: Mapping[str, Any], *, now: float | None = None) -> LiveBook | None:
    if not isinstance(raw, Mapping):
        return None
    try:
        book_id = validate_book_id(raw.get("id"))
    except ValueError:
        return None
    title = _clean_text(raw.get("name", raw.get("title")), 1000) or ""
    if not title:
        return None
    authors_raw = raw.get("authors", [])
    if isinstance(authors_raw, str):
        authors = [_clean_text(authors_raw, 300)]
    elif isinstance(authors_raw, (list, tuple)):
        authors = [_clean_text(item, 300) for item in authors_raw]
    else:
        authors = []
    authors = [item for item in authors if item]
    year_value = _number(raw.get("year"), integer=True)
    year = year_value if year_value is not None and 0 <= year_value <= 9999 else None
    size_bytes, size_text = parse_size(raw.get("size"))
    rating = _number(raw.get("rating"))
    if rating is not None:
        rating = max(-100.0, min(100.0, float(rating)))
    extension = _clean_text(raw.get("extension", raw.get("format")), 20)
    if extension:
        extension = extension.lower().lstrip(".")
        if not re.fullmatch(r"[a-z0-9]{1,10}", extension):
            extension = None
    stamp = float(time.time() if now is None else now)
    return LiveBook(
        id=book_id,
        title=title,
        authors=authors,
        publisher=_clean_text(raw.get("publisher"), 500),
        year=year,
        language=_clean_text(raw.get("language"), 100),
        extension=extension,
        size_bytes=size_bytes,
        size_text=size_text,
        rating=rating,
        isbns=[],  # list results do not contain ISBNs in v0.0.17
        first_seen=stamp,
        last_seen=stamp,
    )


def normalize_search(payload: Any, *, requested_page: int | None = None, page_size: int = SEARCH_PAGE_SIZE) -> tuple[list[LiveBook], int, int]:
    if not isinstance(payload, Mapping) or not isinstance(payload.get("books"), list):
        raise LiveError("bad_output", member_message("protocol_mismatch"))
    page = _number(payload.get("page", requested_page if requested_page is not None else 1), integer=True)
    if page is None or page < 1:
        raise LiveError("bad_output", member_message("protocol_mismatch"))
    total_pages = _number(payload.get("total_pages"), integer=True)
    raw_count = len(payload["books"])
    if total_pages is None or total_pages < 1:
        # The CLI itself falls back to the requested page when EAPI omits
        # pagination.current, but leaves pagination.total_pages at zero.  That
        # produced a valid JSON response which this adapter rejected as
        # bad_output on "Load more".  When upstream omits the total, a full
        # page proves at least one more page may exist; a short/empty page is
        # the end.  Normal responses keep the server's total unchanged.
        total_pages = page + 1 if raw_count >= max(1, int(page_size)) else max(1, page)
    elif total_pages < page:
        total_pages = page
    books: list[LiveBook] = []
    by_id: dict[str, LiveBook] = {}
    for item in payload["books"]:
        book = normalize_book(item)
        if book is None:
            continue
        previous = by_id.get(book["id"])
        if previous is None:
            by_id[book["id"]] = book
            books.append(book)
        else:
            # Keep the richer duplicate while retaining first-seen ordering.
            for key, value in book.items():
                if previous.get(key) in (None, "", [], 0) and value not in (None, "", [], 0):
                    previous[key] = value
    return books, int(page), int(total_pages)


@dataclass(frozen=True)
class Profile:
    quota_known: bool
    daily_remaining: int | None
    daily_limit: int | None
    daily_amount: int | None
    fetched_at: float


class Config:
    """Runtime config. Missing/invalid feature config fails closed."""

    DEFAULTS = {
        "search_enabled": False,
        "downloads_enabled": False,
        "auto_fallback": False,
        "per_client_daily_downloads": 10,
    }

    def __init__(
        self,
        root: str | os.PathLike[str] = ROOT,
        *,
        flags_path: str | os.PathLike[str] | None = None,
        cache_path: str | os.PathLike[str] | None = None,
        stage_path: str | os.PathLike[str] | None = None,
        binary: str | os.PathLike[str] | None = None,
        search_ttl: float = 6 * 3600,
        empty_ttl: float = 6 * 3600,
        quota_ttl: float = 300,
        profile_ttl: float = 300,
        search_timeout: float = 30,
        download_timeout: float = 20 * 60,
        max_download_size: int = MAX_DOWNLOAD_SIZE,
        accounts_root: str | os.PathLike[str] | None = None,
    ):
        self.root = Path(root).resolve()
        self.flags_path = Path(flags_path or self.root / "zlib_live.json").resolve()
        self.cache_path = Path(cache_path or os.environ.get("SWARMHOLLER_ZLIB_CACHE") or self.root / "zlib_live.db").resolve()
        self.stage_path = Path(stage_path or os.environ.get("SWARMHOLLER_ZLIB_STAGE") or self.root / "downloads" / ".zlive-staging").resolve()
        self.accounts_root = Path(accounts_root or os.environ.get("SWARMHOLLER_ZLIB_ACCOUNTS") or self.root / "data" / "zlib-accounts").resolve()
        self._binary_override = str(binary or os.environ.get("SWARMHOLLER_ZLIB_BIN") or "").strip()
        self.search_ttl = float(search_ttl)
        self.empty_ttl = float(empty_ttl)
        self.quota_ttl = float(quota_ttl)
        self.profile_ttl = float(profile_ttl)
        self.search_timeout = float(search_timeout)
        self.download_timeout = float(download_timeout)
        self.max_download_size = int(max_download_size)
        self._flags = dict(self.DEFAULTS)
        self.reload_flags()

    def reload_flags(self) -> dict[str, Any]:
        values = dict(self.DEFAULTS)
        try:
            if self.flags_path.is_file():
                raw = json.loads(self.flags_path.read_text(encoding="utf-8"))
                if not isinstance(raw, Mapping):
                    raise ValueError("flags must be an object")
                for key in self.DEFAULTS:
                    if key in raw:
                        if key == "per_client_daily_downloads":
                            parsed = int(raw[key])
                            values[key] = max(0, min(1000, parsed))
                        else:
                            values[key] = bool(raw[key])
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
            LOG.warning("zlib live flags invalid; feature remains disabled: %s", redact_text(exc))
            values = dict(self.DEFAULTS)
            values["search_enabled"] = False
            values["downloads_enabled"] = False
        if values["downloads_enabled"] and not values["search_enabled"]:
            values["downloads_enabled"] = False
        self._flags = values
        return dict(values)

    @property
    def flags(self) -> dict[str, Any]:
        return dict(self._flags)

    def save_flags(self, values: Mapping[str, Any]) -> dict[str, Any]:
        merged = dict(self._flags)
        for key in self.DEFAULTS:
            if key in values:
                if key == "per_client_daily_downloads":
                    merged[key] = max(0, min(1000, int(values[key])))
                else:
                    merged[key] = bool(values[key])
        if merged["downloads_enabled"] and not merged["search_enabled"]:
            raise ValueError("downloads_enabled requires search_enabled")
        self.flags_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.flags_path.with_name(self.flags_path.name + ".tmp-" + uuid.uuid4().hex)
        temporary.write_text(json.dumps(merged, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temporary, self.flags_path)
        self._flags = merged
        return dict(merged)

    def binary_path(self) -> str | None:
        if self._binary_override:
            candidate = Path(self._binary_override).expanduser()
            return str(candidate) if candidate.is_file() else None
        found = shutil.which("zlib")
        if found:
            return found
        if sys.platform == "win32":
            candidate = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / "zlib.exe"
            if candidate.is_file():
                return str(candidate)
        return None


class Runner:
    """Bounded argv-only process runner with concurrent pipe draining."""

    def __init__(self, binary: str | os.PathLike[str] | None = None, *, env: Mapping[str, str] | None = None, output_limit: int = MAX_SEARCH_OUTPUT):
        self.binary = str(binary) if binary else None
        self.env = dict(env or {})
        self.output_limit = int(output_limit)

    @staticmethod
    def _kill_tree(process: subprocess.Popen[Any]) -> None:
        try:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            else:
                try:
                    os.killpg(os.getpgid(process.pid), signal.SIGKILL)
                except (ProcessLookupError, OSError):
                    process.kill()
        except OSError:
            try:
                process.kill()
            except OSError:
                pass

    def run(
        self,
        args: Iterable[str],
        timeout: float,
        *,
        progress_cb: Callable[[str], None] | None = None,
        stall_timeout: float | None = None,
    ) -> RunResult:
        if not self.binary:
            return RunResult(-127, "", "")
        command = [self.binary, *(str(item) for item in args)]
        environment = os.environ.copy()
        # Only explicitly supplied upstream variables are overlaid.  Callers do
        # not pass credentials through argv or duplicate session material.
        for key, value in self.env.items():
            if key.startswith("ZLIB_"):
                environment[key] = str(value)
        creationflags = 0
        start_new_session = False
        if sys.platform == "win32":
            creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        else:
            start_new_session = True
        try:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                shell=False,
                env=environment,
                creationflags=creationflags,
                start_new_session=start_new_session,
            )
        except (FileNotFoundError, PermissionError, OSError) as exc:
            return RunResult(-127, "", redact_text(exc))

        streams: dict[str, bytearray] = {"stdout": bytearray(), "stderr": bytearray()}
        finished = threading.Event()
        last_stderr = [time.monotonic()]

        def drain(name: str, stream: Any) -> None:
            try:
                while True:
                    chunk = stream.read(4096)
                    if not chunk:
                        break
                    if name == "stderr":
                        last_stderr[0] = time.monotonic()
                        if progress_cb:
                            try:
                                progress_cb(chunk.decode("utf-8", errors="replace"))
                            except Exception:
                                pass
                    target = streams[name]
                    target.extend(chunk)
                    cap = self.output_limit if name == "stdout" else MAX_STDERR
                    if len(target) > cap:
                        del target[: len(target) - cap]
            finally:
                try:
                    stream.close()
                except Exception:
                    pass

        threads = [threading.Thread(target=drain, args=(name, getattr(process, name)), daemon=True) for name in ("stdout", "stderr")]
        for thread in threads:
            thread.start()
        deadline = time.monotonic() + max(0.01, float(timeout))
        timed_out = False
        while process.poll() is None:
            now = time.monotonic()
            if now >= deadline or (stall_timeout and now - last_stderr[0] >= stall_timeout):
                timed_out = True
                self._kill_tree(process)
                break
            time.sleep(min(0.05, max(0.01, deadline - now)))
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self._kill_tree(process)
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
        for thread in threads:
            thread.join(timeout=2)
        code = None if timed_out else process.returncode
        stdout = bytes(streams["stdout"]).decode("utf-8", errors="replace")
        stderr = redact_text(bytes(streams["stderr"]).decode("utf-8", errors="replace"), MAX_STDERR)
        return RunResult(code, stdout, stderr)


SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS live_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS live_books (
  book_id TEXT PRIMARY KEY, numeric_id TEXT, title TEXT NOT NULL DEFAULT '', authors_json TEXT NOT NULL DEFAULT '[]',
  publisher TEXT, year INTEGER, language TEXT, extension TEXT, size_bytes INTEGER, size_text TEXT, rating REAL,
  isbns_json TEXT NOT NULL DEFAULT '[]', first_seen REAL NOT NULL, last_seen REAL NOT NULL, raw_json TEXT
);
CREATE INDEX IF NOT EXISTS live_books_numeric ON live_books(numeric_id);
CREATE INDEX IF NOT EXISTS live_books_last_seen ON live_books(last_seen);
CREATE TABLE IF NOT EXISTS live_queries (
  query_key TEXT PRIMARY KEY, query_text TEXT NOT NULL, filters_json TEXT NOT NULL, page INTEGER NOT NULL,
  total_pages INTEGER, result_count INTEGER, status TEXT NOT NULL, error_class TEXT, fetched_at REAL,
  expires_at REAL, duration_ms INTEGER, upstream_version TEXT
);
CREATE INDEX IF NOT EXISTS live_queries_expires ON live_queries(expires_at);
CREATE TABLE IF NOT EXISTS live_query_results (
  query_key TEXT NOT NULL REFERENCES live_queries(query_key) ON DELETE CASCADE,
  book_id TEXT NOT NULL REFERENCES live_books(book_id) ON DELETE CASCADE,
  rank INTEGER NOT NULL, PRIMARY KEY(query_key, book_id)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS live_results_book ON live_query_results(book_id);
CREATE TABLE IF NOT EXISTS live_fetches (
  book_id TEXT PRIMARY KEY, job_id TEXT, path TEXT, format TEXT, size_bytes INTEGER, sha256 TEXT, md5 TEXT,
  verified INTEGER NOT NULL DEFAULT 0, ambiguous INTEGER NOT NULL DEFAULT 0, downloaded_at REAL, updated_at REAL
);
CREATE TABLE IF NOT EXISTS live_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, operation TEXT NOT NULL, query_hash TEXT,
  result_count INTEGER, duration_ms INTEGER, exit_class TEXT, detail TEXT
);
CREATE INDEX IF NOT EXISTS live_events_ts ON live_events(ts DESC);
"""


class LiveCache:
    def __init__(self, path: str | os.PathLike[str]):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init()

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=5.0, check_same_thread=False)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=5000")
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
        return db

    @contextmanager
    def _db(self):
        db = self._connect()
        try:
            yield db
        finally:
            db.close()

    def _init(self):
        with self._lock, self._db() as db:
            db.executescript(SCHEMA)
            try:
                db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS live_books_fts USING fts5(title, authors, publisher, content='')")
            except sqlite3.OperationalError:
                LOG.warning("SQLite FTS5 unavailable; live cache remains usable")
            db.execute("INSERT OR IGNORE INTO live_meta(key,value) VALUES('schema_version','1')")
            db.commit()

    @staticmethod
    def key(query: str, page: int, filters: Mapping[str, Any]) -> str:
        canonical = json.dumps({"q": unicodedata.normalize("NFKC", query).casefold(), "page": int(page), "filters": filters}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def get_query(self, key: str) -> dict[str, Any] | None:
        with self._db() as db:
            row = db.execute("SELECT * FROM live_queries WHERE query_key=?", (key,)).fetchone()
            if not row:
                return None
            result = dict(row)
            hits = db.execute("SELECT b.* FROM live_query_results r JOIN live_books b ON b.book_id=r.book_id WHERE r.query_key=? ORDER BY r.rank", (key,)).fetchall()
        result["books"] = [self._book_from_row(dict(item)) for item in hits]
        return result

    def put_search(self, key: str, query: str, filters: Mapping[str, Any], page: int, total_pages: int, books: list[LiveBook], *, fetched_at: float, duration_ms: int, version: str | None):
        with self._lock, self._db() as db:
            db.execute("INSERT OR REPLACE INTO live_queries(query_key,query_text,filters_json,page,total_pages,result_count,status,error_class,fetched_at,expires_at,duration_ms,upstream_version) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (key, query, json.dumps(filters, sort_keys=True, ensure_ascii=False), page, total_pages, len(books), "ok" if books else "empty", None, fetched_at, fetched_at, duration_ms, version))
            db.execute("DELETE FROM live_query_results WHERE query_key=?", (key,))
            for book in books:
                now = float(book["last_seen"])
                db.execute("INSERT INTO live_books(book_id,numeric_id,title,authors_json,publisher,year,language,extension,size_bytes,size_text,rating,isbns_json,first_seen,last_seen,raw_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(book_id) DO UPDATE SET title=excluded.title,authors_json=excluded.authors_json,publisher=excluded.publisher,year=excluded.year,language=excluded.language,extension=excluded.extension,size_bytes=excluded.size_bytes,size_text=excluded.size_text,rating=excluded.rating,last_seen=excluded.last_seen", (book["id"], book["id"].split(":", 1)[0], book["title"], json.dumps(book["authors"], ensure_ascii=False), book.get("publisher"), book.get("year"), book.get("language"), book.get("extension"), book.get("size_bytes"), book.get("size_text"), book.get("rating"), json.dumps(book.get("isbns", [])), now, now, None))
                db.execute("INSERT INTO live_query_results(query_key,book_id,rank) VALUES(?,?,?)", (key, book["id"], books.index(book)))
                try:
                    db.execute("INSERT INTO live_books_fts(rowid,title,authors,publisher) VALUES((SELECT rowid FROM live_books WHERE book_id=?),?,?,?) ON CONFLICT(rowid) DO UPDATE SET title=excluded.title,authors=excluded.authors,publisher=excluded.publisher", (book["id"], book["title"], " ".join(book["authors"]), book.get("publisher") or ""))
                except sqlite3.OperationalError:
                    pass
            try:
                # The FTS table is a disposable search aid.  Rebuilding it is
                # optional and must never make a successful upstream result fail.
                db.execute("DELETE FROM live_books_fts")
                db.execute("INSERT INTO live_books_fts(rowid,title,authors,publisher) SELECT rowid,title,authors_json,COALESCE(publisher,'') FROM live_books")
            except sqlite3.OperationalError:
                pass
            db.commit()

    @staticmethod
    def _book_from_row(row: Mapping[str, Any]) -> LiveBook:
        return LiveBook(id=row["book_id"], title=row["title"], authors=json.loads(row.get("authors_json") or "[]"), publisher=row.get("publisher"), year=row.get("year"), language=row.get("language"), extension=row.get("extension"), size_bytes=row.get("size_bytes"), size_text=row.get("size_text"), rating=row.get("rating"), isbns=json.loads(row.get("isbns_json") or "[]"), first_seen=row.get("first_seen"), last_seen=row.get("last_seen"))

    def get_book(self, book_id: str) -> LiveBook | None:
        with self._db() as db:
            row = db.execute("SELECT * FROM live_books WHERE book_id=?", (book_id,)).fetchone()
        return self._book_from_row(dict(row)) if row else None

    def remember_fetch(self, book_id: str, **values):
        fields = {"book_id": book_id, "updated_at": time.time(), **values}
        columns = ["book_id", "job_id", "path", "format", "size_bytes", "sha256", "md5", "verified", "ambiguous", "downloaded_at", "updated_at"]
        values_list = [fields.get(column) for column in columns]
        with self._lock, self._db() as db:
            db.execute("INSERT OR REPLACE INTO live_fetches(" + ",".join(columns) + ") VALUES(" + ",".join("?" for _ in columns) + ")", values_list)
            db.commit()

    def get_fetch(self, book_id: str) -> dict[str, Any] | None:
        with self._db() as db:
            row = db.execute("SELECT * FROM live_fetches WHERE book_id=?", (book_id,)).fetchone()
        return dict(row) if row else None

    def event(self, operation: str, *, query: str | None = None, result_count: int | None = None, duration_ms: int | None = None, exit_class: str | None = None, detail: str | None = None):
        query_hash = hashlib.sha256(query.encode("utf-8")).hexdigest()[:16] if query is not None else None
        with self._lock, self._db() as db:
            db.execute("INSERT INTO live_events(ts,operation,query_hash,result_count,duration_ms,exit_class,detail) VALUES(?,?,?,?,?,?,?)", (time.time(), operation, query_hash, result_count, duration_ms, exit_class, redact_text(detail, 300) if detail else None))
            db.execute("DELETE FROM live_events WHERE id NOT IN (SELECT id FROM live_events ORDER BY id DESC LIMIT 200)")
            db.commit()

    def stats(self) -> dict[str, Any]:
        with self._db() as db:
            books = db.execute("SELECT count(*) FROM live_books").fetchone()[0]
            queries = db.execute("SELECT count(*) FROM live_queries").fetchone()[0]
            fetches = db.execute("SELECT count(*) FROM live_fetches WHERE verified=1").fetchone()[0]
            events = [dict(row) for row in db.execute("SELECT ts,operation,query_hash,result_count,duration_ms,exit_class,detail FROM live_events ORDER BY id DESC LIMIT 20")]
        try:
            size = self.path.stat().st_size
        except OSError:
            size = 0
        return {"books": int(books), "queries": int(queries), "fetches": int(fetches), "size_bytes": size, "events": events}

    def clear(self):
        with self._lock, self._db() as db:
            for table in ("live_query_results", "live_queries", "live_books", "live_books_fts", "live_events"):
                try:
                    db.execute("DELETE FROM " + table)
                except sqlite3.OperationalError:
                    pass
            db.commit()


class ZlibLive:
    """Adapter, cache, quota and safety policy for live Z-Library operations."""

    def __init__(self, config: Config | None = None, *, runner: Runner | None = None, cache: LiveCache | None = None, local_search: Callable[..., Any] | None = None, accounts: zlib_accounts.AccountPool | None = None):
        self.config = config or Config()
        self.runner = runner or Runner(self.config.binary_path())
        self.cache = cache or LiveCache(self.config.cache_path)
        self.local_search = local_search
        # A pool file present under the configured root activates multi-account
        # mode. Existing single-account installs (no pool file) are untouched.
        self.accounts = accounts
        self._maybe_load_accounts()
        self._profile: Profile | None = None
        self._profile_lock = threading.RLock()
        self._profile_last_checked_at = 0.0
        # None means no sign-in evidence has been observed yet.  Only an exit
        # code 3 sets this to True; a successful CLI call clears it.
        self._signed_out: bool | None = None
        self._doctor: dict[str, Any] | None = None
        self._version: str | None = None
        self._flight_lock = threading.RLock()
        self._flights: dict[str, tuple[threading.Event, dict[str, Any]]] = {}
        self._rate_lock = threading.RLock()
        self._rates: dict[str, deque[float]] = defaultdict(deque)
        self._circuit_lock = threading.RLock()
        self._network_failures: deque[float] = deque()
        self._circuit_until = 0.0
        # One upstream download at a time.  The slot records who holds it so a
        # job can only release its own slot, and a holder that outlives every
        # download deadline is reclaimed instead of blocking the service.
        self._download_lock = threading.Condition(threading.Lock())
        self._download_active = False
        self._download_owner: str | None = None
        self._download_since = 0.0
        self._client_downloads: dict[str, deque[float]] = defaultdict(deque)

    def _maybe_load_accounts(self) -> None:
        """Hot-activate a pool created by `zlib_accounts.py add` while the service runs."""
        if self.accounts is not None:
            return
        pool_file = Path(self.config.accounts_root) / "account_pool.db"
        if not pool_file.is_file():
            return
        try:
            candidate_pool = zlib_accounts.AccountPool(self.config.accounts_root, binary=self.config.binary_path())
            if candidate_pool.count() > 0:
                self.accounts = candidate_pool
        except Exception as exc:
            LOG.warning("zlib account pool unavailable; using single-account mode: %s", redact_text(exc))

    def _runner_for(self, account: zlib_accounts.Account | None) -> Runner:
        """A Runner whose child process sees exactly this account's data dir."""
        if account is None:
            return self.runner
        environment = dict(self.runner.env)
        environment["ZLIB_DATA_DIR"] = str(Path(account.data_dir).resolve())
        return Runner(self.runner.binary, env=environment, output_limit=self.runner.output_limit)

    def _pool_summary(self) -> dict[str, Any]:
        return self.accounts.summary() if self.accounts else {}

    def _admin_account_pool(self) -> zlib_accounts.AccountPool:
        """Pool for admin account management, even before the first row exists.

        Unlike _maybe_load_accounts this does not switch the live adapter into
        pool mode for an empty database; single-account mode stays intact until
        an account is actually added.
        """
        self._maybe_load_accounts()
        if self.accounts is not None:
            return self.accounts
        return zlib_accounts.AccountPool(self.config.accounts_root, binary=self.config.binary_path())

    def _accounts_changed(self, pool: zlib_accounts.AccountPool) -> None:
        if pool.count() > 0:
            self.accounts = pool
        elif self.accounts is pool:
            self.accounts = None
        self._profile = None
        self._profile_last_checked_at = 0.0

    def admin_accounts(self) -> dict[str, Any]:
        return self._admin_account_pool().admin_snapshot()

    def add_account(self, alias: str | None, email: str, password: str) -> dict[str, Any]:
        pool = self._admin_account_pool()
        alias = (alias or "").strip().lower() or pool.next_alias()
        if not str(email or "").strip() or "@" not in str(email):
            raise ValueError("Enter a valid e-mail address.")
        if not str(password or ""):
            raise ValueError("Enter the account password.")
        pool.add(alias, email=str(email).strip(), password=str(password))
        self._accounts_changed(pool)
        return pool.admin_snapshot()

    def probe_account(self, alias: str) -> dict[str, Any]:
        pool = self._admin_account_pool()
        pool.refresh(alias, timeout=20)
        self._accounts_changed(pool)
        return pool.admin_snapshot()

    def reset_account(self, alias: str) -> dict[str, Any]:
        pool = self._admin_account_pool()
        pool.reset([alias])
        try:
            pool.refresh(alias, timeout=20)
        except zlib_accounts.AccountPoolError:
            pass
        self._accounts_changed(pool)
        return pool.admin_snapshot()

    def relogin_account(self, alias: str) -> dict[str, Any]:
        pool = self._admin_account_pool()
        creds = pool.get_credentials(alias)
        if not creds or not creds.get("email") or not creds.get("password"):
            raise ValueError("No saved e-mail/password for this account (session was imported without a password).")
        pool.relogin(alias, creds["email"], creds["password"])
        self._accounts_changed(pool)
        return pool.admin_snapshot()

    def remove_account(self, alias: str, *, purge: bool = True) -> dict[str, Any]:
        pool = self._admin_account_pool()
        pool.remove(alias, purge=purge)
        self._accounts_changed(pool)
        return pool.admin_snapshot()

    def probe_all_accounts(self) -> dict[str, Any]:
        pool = self._admin_account_pool()
        pool.refresh_many(force=True, include_blocked=True, timeout=20)
        self._accounts_changed(pool)
        return pool.admin_snapshot()

    def reset_all_accounts(self) -> dict[str, Any]:
        pool = self._admin_account_pool()
        pool.reset(None)
        self._accounts_changed(pool)
        return pool.admin_snapshot()

    @property
    def download_active(self) -> bool:
        with self._download_lock:
            self._reclaim_stale_slot_locked()
            return self._download_active

    def _slot_stale_after(self) -> float:
        # A download is killed by the runner at download_timeout; anything held
        # well past that is a leaked slot (for example a crashed caller).
        return float(self.config.download_timeout) + 300.0

    def _reclaim_stale_slot_locked(self) -> None:
        if self._download_active and time.monotonic() - self._download_since > self._slot_stale_after():
            LOG.warning("live download slot held past every deadline; reclaiming it")
            self.cache.event("download", exit_class="slot_reclaimed")
            self._download_active = False
            self._download_owner = None
            self._download_lock.notify_all()

    def acquire_download_slot(self, owner: str | None = None, *, wait: float = 0.0, should_stop: Callable[[], bool] | None = None) -> bool:
        """Take the single download slot, optionally waiting up to `wait` seconds.

        `owner` identifies the holder (a job id); only that owner can release it.
        `should_stop` is polled while waiting so a cancelled job stops waiting.
        """
        deadline = time.monotonic() + max(0.0, float(wait))
        with self._download_lock:
            while True:
                self._reclaim_stale_slot_locked()
                if not self._download_active:
                    self._download_active = True
                    self._download_owner = owner
                    self._download_since = time.monotonic()
                    return True
                if owner is not None and self._download_owner == owner:
                    return True
                remaining = deadline - time.monotonic()
                if remaining <= 0 or (should_stop is not None and should_stop()):
                    return False
                self._download_lock.wait(min(remaining, 0.5))

    def release_download_slot(self, owner: str | None = None):
        """Release the slot.  With an owner, only that owner's slot is released."""
        with self._download_lock:
            if owner is not None and self._download_owner not in (None, owner):
                return
            self._download_active = False
            self._download_owner = None
            self._download_lock.notify_all()

    def _rate_check(self, client: str) -> int | None:
        now = time.monotonic()
        key = client or "anonymous"
        with self._rate_lock:
            calls = self._rates[key]
            while calls and now - calls[0] >= 3600:
                calls.popleft()
            if len(calls) >= 60:
                return max(1, int(3600 - (now - calls[0])))
            minute = [stamp for stamp in calls if now - stamp < 60]
            if len(minute) >= 6:
                return max(1, int(60 - (now - minute[0])))
            calls.append(now)
        return None

    def _circuit_is_open(self) -> bool:
        with self._circuit_lock:
            return time.monotonic() < self._circuit_until

    def _network_failure(self):
        now = time.monotonic()
        with self._circuit_lock:
            while self._network_failures and now - self._network_failures[0] >= 300:
                self._network_failures.popleft()
            self._network_failures.append(now)
            if len(self._network_failures) >= 3:
                self._circuit_until = now + 120

    def _network_success(self):
        with self._circuit_lock:
            self._network_failures.clear()
            self._circuit_until = 0.0

    def _run_json(self, operation: str, args: list[str], timeout: float, *, retry_search: bool = False, progress_cb: Callable[[str], None] | None = None, stall_timeout: float | None = None, account: zlib_accounts.Account | None = None) -> tuple[str, Any, str, int | None]:
        if not self.runner.binary:
            self.cache.event(operation, exit_class="not_installed")
            raise LiveError("not_installed")
        runner = self._runner_for(account)
        attempts = 2 if retry_search else 1
        result: RunResult | None = None
        for attempt in range(attempts):
            started = time.monotonic()
            result = runner.run(args, timeout, progress_cb=progress_cb, stall_timeout=stall_timeout)
            elapsed = int((time.monotonic() - started) * 1000)
            code, stdout, stderr = result
            classification = classify_exit(code)
            if code == 1 and retry_search and attempt == 0:
                time.sleep(2)
                continue
            if code == 4:
                self._network_failure()
            elif code == 0:
                self._network_success()
            if code == 3:
                self._signed_out = True
            elif code == 0:
                self._signed_out = False
            if account is not None:
                if code == 1 and zlib_accounts.is_quota_error(stderr, code):
                    classification = "quota_exhausted"
                    self.accounts.mark_quota_hit(account.alias, stderr)
                elif code == 3:
                    self.accounts.mark_error(account.alias, "signed_out", stderr)
                elif code == 4:
                    self.accounts.mark_error(account.alias, "network", stderr)
                elif code == 0:
                    self.accounts.note_ok(account.alias)
            if code != 0:
                self.cache.event(operation, duration_ms=elapsed, exit_class=classification, detail=stderr)
                raise LiveError(classification, retry_after=120 if classification == "network" else None)
            try:
                payload = json.loads(stdout)
            except (TypeError, ValueError, json.JSONDecodeError):
                self.cache.event(operation, duration_ms=elapsed, exit_class="bad_output", detail="invalid JSON")
                raise LiveError("bad_output", member_message("protocol_mismatch"))
            self.cache.event(operation, duration_ms=elapsed, exit_class="ok")
            return classification, payload, stderr, elapsed
        raise LiveError("upstream")

    def version(self, refresh: bool = False) -> dict[str, Any]:
        if self._version is not None and not refresh:
            return {"available": bool(self.runner.binary), "version": self._version, "error": None}
        if not self.runner.binary:
            return {"available": False, "version": None, "error": "not_installed"}
        try:
            result = self.runner.run(["version"], 20)
            code, stdout, stderr = result
            if code != 0:
                return {"available": True, "version": None, "error": classify_exit(code)}
            self._signed_out = False
            text = _clean_text(stdout, 200) or ""
            match = re.search(r"(?:version\s+)?(v?[0-9]+(?:\.[0-9]+){1,3})", text, re.I)
            self._version = match.group(1) if match else text[:100] or None
            return {"available": True, "version": self._version, "error": None}
        except Exception:
            return {"available": True, "version": None, "error": "upstream"}

    def profile(self, refresh: bool = False) -> Profile:
        self._maybe_load_accounts()
        with self._profile_lock:
            now = time.time()
            if self.accounts is not None:
                # Refresh only due accounts (stale cache, unprobed, or an expired
                # block). force=True on admin_check probes every slot explicitly.
                try:
                    self.accounts.refresh_many(ttl=self.config.profile_ttl, force=False)
                except Exception as exc:
                    LOG.warning("zlib account probe failed: %s", redact_text(exc))
                summary = self.accounts.summary()
                known = summary["quota_known"] > 0
                profile = Profile(
                    known,
                    int(summary["remaining"]) if known and summary["remaining"] is not None else None,
                    int(summary["limit"]) if known and summary["limit"] is not None else None,
                    int(summary["used"]) if known and summary["used"] is not None else None,
                    time.time(),
                )
                self._profile = profile
                self._profile_last_checked_at = profile.fetched_at
                enabled = int(summary.get("enabled") or 0)
                self._signed_out = enabled > 0 and int(summary.get("signed_out") or 0) >= enabled
                return profile
            if self._profile and not refresh and now - self._profile.fetched_at < self.config.profile_ttl:
                return self._profile
            # Keep the attempted-check timestamp even when the CLI fails.  This
            # prevents status polling from retrying a signed-out/unreachable
            # profile on every browser request.
            self._profile_last_checked_at = now
            _, payload, _, _ = self._run_json("profile", ["profile", "--json"], 20)
            if not isinstance(payload, Mapping):
                raise LiveError("bad_output", member_message("protocol_mismatch"))
            quota_known = bool(payload.get("quota_known", False))
            def safe_int(value):
                number = _number(value, integer=True)
                return int(number) if number is not None else None
            profile = Profile(quota_known, safe_int(payload.get("daily_remaining")) if quota_known else None, safe_int(payload.get("daily_allowed")) if quota_known else None, safe_int(payload.get("daily_amount")) if quota_known else None, time.time())
            self._profile = profile
            self._profile_last_checked_at = profile.fetched_at
            return profile

    def doctor(self, refresh: bool = False) -> dict[str, Any]:
        if self._doctor is not None and not refresh and time.time() - self._doctor.get("checked_at", 0) < 300:
            return dict(self._doctor)
        try:
            _, payload, _, _ = self._run_json("doctor", ["doctor", "--json"], 45)
            if not isinstance(payload, list):
                raise LiveError("bad_output", member_message("protocol_mismatch"))
            working = 0
            for item in payload:
                if isinstance(item, Mapping) and str(item.get("status", "")).lower() in {"working", "ok", "reachable", "up", "healthy"}:
                    working += 1
            self._doctor = {"working": working, "count": len(payload), "checked_at": time.time(), "error": None}
        except LiveError as exc:
            self._doctor = {"working": 0, "count": 0, "checked_at": time.time(), "error": exc.code}
            raise
        return dict(self._doctor)

    @staticmethod
    def _filters(extensions=None, languages=None, year_from=None, year_to=None, order=None) -> dict[str, Any]:
        ext = sorted({str(item).strip().lower().lstrip(".") for item in (extensions or []) if str(item).strip()})
        lang = sorted({str(item).strip() for item in (languages or []) if str(item).strip()})
        return {"ext": ext, "language": lang, "from_year": year_from, "to_year": year_to, "order": order}

    def _row(self, book: LiveBook, state: str, *, cached_at: float | None = None) -> dict[str, Any]:
        local = self.reconcile(book)
        output = dict(book)
        output["local"] = local
        output["provenance"] = "live" if state == "fresh" else "cached"
        output["cache_age_seconds"] = max(0, int(time.time() - cached_at)) if cached_at else 0
        output["freshness"] = state
        return output

    def search(self, query: str, page: int = 1, extensions=None, languages=None, client: str = "", refresh: bool = False, year_from=None, year_to=None, order=None) -> dict[str, Any]:
        self._maybe_load_accounts()
        if not self.config.flags.get("search_enabled"):
            raise LiveDisabled()
        query = normalize_query(query)
        try:
            page = int(page)
        except (TypeError, ValueError):
            raise ValueError("page must be a positive integer")
        if page < 1 or page > 1000:
            raise ValueError("page is out of range")
        filters = self._filters(extensions, languages, year_from, year_to, order)
        key = self.cache.key(query, page, filters)
        cached = self.cache.get_query(key)
        now = time.time()
        ttl = self.config.empty_ttl if cached and not cached.get("books") else self.config.search_ttl
        if cached and cached.get("fetched_at") and not refresh and now - float(cached["fetched_at"]) < ttl:
            return {"state": "cached", "cached_at": datetime.fromtimestamp(float(cached["fetched_at"]), timezone.utc).isoformat(), "page": page, "total_pages": int(cached.get("total_pages") or 1), "rows": [self._row(book, "cached", cached_at=float(cached["fetched_at"])) for book in cached["books"]], "notice": None}
        if self._circuit_is_open():
            if cached:
                return {"state": "stale", "cached_at": datetime.fromtimestamp(float(cached.get("fetched_at") or now), timezone.utc).isoformat(), "page": page, "total_pages": int(cached.get("total_pages") or 1), "rows": [self._row(book, "stale", cached_at=float(cached.get("fetched_at") or now)) for book in cached["books"]], "notice": "circuit_open"}
            raise LiveError("circuit_open")
        retry_after = self._rate_check(client)
        if retry_after is not None and not cached:
            raise LiveError("rate_limited", retry_after=retry_after)
        with self._flight_lock:
            existing = self._flights.get(key)
            if existing is None:
                event = threading.Event()
                holder: dict[str, Any] = {}
                self._flights[key] = (event, holder)
                owner = True
            else:
                event, holder = existing
                owner = False
        if not owner:
            event.wait(timeout=self.config.search_timeout + 5)
            if "error" in holder:
                if cached:
                    return {"state": "stale", "cached_at": datetime.fromtimestamp(float(cached.get("fetched_at") or now), timezone.utc).isoformat(), "page": page, "total_pages": int(cached.get("total_pages") or 1), "rows": [self._row(book, "stale", cached_at=float(cached.get("fetched_at") or now)) for book in cached["books"]], "notice": holder["error"].code}
                raise holder["error"]
            return holder["result"]
        try:
            args = ["search", query, "--json", "--count", str(SEARCH_PAGE_SIZE), "--page", str(page)]
            for ext in filters["ext"]:
                args.extend(["--ext", ext])
            for language in filters["language"]:
                args.extend(["--language", language])
            if year_from is not None:
                args.extend(["--from-year", str(year_from)])
            if year_to is not None:
                args.extend(["--to-year", str(year_to)])
            if order:
                args.extend(["--order", str(order)])
            if self.accounts is not None:
                tried: set[str] = set()
                last_exc: LiveError | None = None
                while True:
                    try:
                        account = self.accounts.pick_any(exclude=tried)
                    except zlib_accounts.NoAccountsAvailable:
                        raise last_exc or LiveError("signed_out" if self._signed_out else "upstream")
                    try:
                        _, payload, _, duration = self._run_json("search", args, self.config.search_timeout, retry_search=True, account=account)
                        break
                    except LiveError as exc:
                        if exc.code in {"signed_out", "quota_exhausted"}:
                            tried.add(account.alias)
                            last_exc = exc
                            continue
                        raise
            else:
                _, payload, _, duration = self._run_json("search", args, self.config.search_timeout, retry_search=True)
            books, actual_page, total_pages = normalize_search(payload, requested_page=page, page_size=SEARCH_PAGE_SIZE)
            fetched = time.time()
            self.cache.put_search(key, query, filters, actual_page, total_pages, books, fetched_at=fetched, duration_ms=duration, version=self._version)
            result = {"state": "fresh", "cached_at": datetime.fromtimestamp(fetched, timezone.utc).isoformat(), "page": actual_page, "total_pages": total_pages, "rows": [self._row(book, "fresh", cached_at=fetched) for book in books], "notice": None}
            holder["result"] = result
            return result
        except LiveError as exc:
            holder["error"] = exc
            self.cache.event("search", query=query, exit_class=exc.code)
            if cached:
                result = {"state": "stale", "cached_at": datetime.fromtimestamp(float(cached.get("fetched_at") or now), timezone.utc).isoformat(), "page": page, "total_pages": int(cached.get("total_pages") or 1), "rows": [self._row(book, "stale", cached_at=float(cached.get("fetched_at") or now)) for book in cached["books"]], "notice": exc.code}
                holder["result"] = result
                return result
            raise
        finally:
            event.set()
            with self._flight_lock:
                self._flights.pop(key, None)

    def book(self, book_id: str) -> dict[str, Any] | None:
        book_id = validate_book_id(book_id)
        book = self.cache.get_book(book_id)
        if book is None:
            return None
        return self._row(book, "cached", cached_at=book.get("last_seen"))

    def reconcile(self, book: Mapping[str, Any]) -> dict[str, Any]:
        book_id = book["id"]
        fetched = self.cache.get_fetch(book_id)
        if fetched and fetched.get("verified"):
            path = Path(fetched.get("path") or "")
            if path.is_file() and not path.is_symlink():
                return {"state": "verified", "md5": fetched.get("md5"), "source_id": None, "job_id": fetched.get("job_id")}
        # Existing stores are queried through a callback only.  No writes are
        # performed and absence of a callback means no local candidate.
        candidates = []
        if self.local_search:
            try:
                candidates = self.local_search(str(book.get("numeric_id") or book_id), "", "", 0, 20) or []
            except TypeError:
                try:
                    candidates = self.local_search(str(book.get("numeric_id") or book_id)) or []
                except Exception:
                    candidates = []
            except Exception:
                candidates = []
        for row in candidates:
            if not isinstance(row, Mapping):
                continue
            path_value = row.get("local_path") or row.get("path")
            path = Path(path_value) if path_value else None
            if path and path.is_file() and not path.is_symlink():
                return {"state": "verified", "md5": row.get("md5"), "source_id": row.get("source_id"), "job_id": None}
        if candidates:
            first = candidates[0] if isinstance(candidates[0], Mapping) else {}
            return {"state": "catalogue", "md5": first.get("md5"), "source_id": first.get("source_id"), "job_id": None}
        return {"state": "none", "md5": None, "source_id": None, "job_id": None}

    def quota_state(self) -> str:
        if not self._profile:
            return "unknown"
        if not self._profile.quota_known:
            return "unknown"
        return "exhausted" if (self._profile.daily_remaining or 0) <= 0 else "available"

    def _client_cap(self, client_limit: int | str | None = None) -> int | None:
        """Effective personal cap for this request; ``None`` means unlimited."""
        raw = self.config.flags.get("per_client_daily_downloads", 10) if client_limit is None else client_limit
        try:
            value = int(raw)
        except (TypeError, ValueError):
            try:
                value = int(self.config.flags.get("per_client_daily_downloads", 10))
            except (TypeError, ValueError):
                value = 10
        if value < 0:
            return None
        return max(0, min(1000, value))

    def client_usage(self) -> dict[str, dict[str, int | float]]:
        """Rolling 24-hour counts and reset moments per opaque member client id.

        A member's allowance window is rolling: it refreshes 24 hours after the
        first still-active download start, not at a fixed midnight boundary.
        """
        now = time.time()
        with self._download_lock:
            snapshot = {key: list(calls) for key, calls in self._client_downloads.items()}
        usage: dict[str, dict[str, int | float]] = {}
        for key, calls in snapshot.items():
            active = [stamp for stamp in calls if now - stamp < 86400]
            if active:
                usage[key] = {"used": len(active), "reset_at": min(active) + 86400}
        return usage

    def member_allowance(self, client: str, client_limit: int | str | None = None) -> dict[str, Any]:
        """Member allowance split into personal cap and shared pooled supply.

        ``remaining`` is what the member can actually start now.  The response
        also carries the usable pool total and limit so the search UI can show
        both instead of implying the personal cap is the library's whole supply.
        Counts only; no account detail.
        """
        cap = self._client_cap(client_limit)
        unlimited = cap is None
        now = time.time()
        with self._download_lock:
            calls = self._client_downloads.get(client or "anonymous")
            used = sum(1 for t in (calls or ()) if now - t < 86400)
            active = [t for t in (calls or ()) if now - t < 86400]
        own_left = None if unlimited else max(0, cap - used)
        reset_at = (min(active) + 86400) if active else None
        pool: int | None = None
        pool_limit: int | None = None
        try:
            if self.accounts is not None:
                summary = self.accounts.summary()
                if int(summary.get("unknown_quota") or 0) == 0 and summary.get("remaining") is not None:
                    pool = max(0, int(summary["remaining"]))
                    pool_limit = int(summary["limit"]) if summary.get("limit") is not None else None
            elif self._profile and self._profile.quota_known and self._profile.daily_remaining is not None:
                pool = max(0, int(self._profile.daily_remaining))
                pool_limit = int(self._profile.daily_limit) if self._profile.daily_limit is not None else None
        except Exception:
            pool, pool_limit = None, None
        if unlimited:
            left = pool if pool is not None else -1
            pool_limited = pool is not None
            limit_value = -1
            own_remaining = -1
        else:
            left = min(own_left, pool) if pool is not None else own_left
            pool_limited = bool(pool is not None and pool < own_left)
            limit_value = cap
            own_remaining = own_left
        return {
            "remaining": left,
            "limit": limit_value,
            "own_remaining": own_remaining,
            "used": used,
            "pool_remaining": pool,
            "pool_limit": pool_limit,
            "pool_known": pool is not None,
            "pool_limited": pool_limited,
            "unlimited": unlimited,
            "reset_at": reset_at,
        }

    def status(self, admin: bool = False, client: str | None = None, client_limit: int | str | None = None) -> dict[str, Any]:
        flags = self.config.flags
        # Status is polled by the browser after startup.  Make one bounded,
        # lazy profile check when live search is enabled so an unknown account
        # is not misreported as signed out; profile() retains the last good
        # state when the refresh fails.
        if flags["search_enabled"] and self.runner.binary is not None:
            with self._profile_lock:
                profile_age = time.time() - self._profile_last_checked_at
            if profile_age >= self.config.profile_ttl:
                try:
                    self.profile(refresh=True)
                except LiveError:
                    pass
        quota = self.quota_state()
        signed_in: bool | None = None if self._signed_out is None else not self._signed_out
        # A download in progress is not "busy" for members: new requests queue
        # in the serial live lane and start as soon as the slot frees.
        available = "off" if not flags["search_enabled"] else "ready"
        if flags["search_enabled"] and self.runner.binary is None:
            available = "unavailable"
        elif self._signed_out is True and flags["search_enabled"]:
            available = "signed_out"
        if not admin:
            result = {
                "search_enabled": bool(flags["search_enabled"]),
                "downloads_enabled": bool(flags["downloads_enabled"]),
                "available": available,
                "quota": quota,
                "admin": False,
                "download_active": self.download_active,
            }
            if client is not None:
                result["allowance"] = self.member_allowance(client, client_limit)
            return result
        version = self.version()
        doctor = self._doctor or {"working": 0, "count": 0, "checked_at": None, "error": None}
        profile = self._profile
        stats = self.cache.stats()
        result = {"flags": flags, "version": version.get("version"), "binary_found": bool(version.get("available")), "signed_in": signed_in, "last_doctor": {"working": doctor.get("working", 0), "checked_at": doctor.get("checked_at"), "error": doctor.get("error")}, "quota": {"known": bool(profile and profile.quota_known), "remaining": profile.daily_remaining if profile and profile.quota_known else None, "limit": profile.daily_limit if profile and profile.quota_known else None}, "cache": {key: stats[key] for key in ("books", "queries", "fetches", "size_bytes")}, "circuit": {"state": "open" if self._circuit_is_open() else "closed", "open_until": self._circuit_until if self._circuit_is_open() else None, "consecutive_failures": len(self._network_failures)}, "events": stats["events"]}
        if self.accounts is not None:
            result["accounts"] = self._pool_summary()
        result["client_usage"] = self.client_usage()
        return result

    def admin_check(self) -> dict[str, Any]:
        self.config.reload_flags()
        version = self.version(refresh=True)
        try:
            doctor = self.doctor(refresh=True)
        except LiveError:
            doctor = self._doctor or {"working": 0, "checked_at": time.time(), "error": "unavailable"}
        if self.accounts is not None:
            try:
                self.accounts.refresh_many(force=True, include_blocked=True)
            except Exception as exc:
                LOG.warning("zlib account refresh failed: %s", redact_text(exc))
        try:
            profile = self.profile(refresh=self.accounts is None)
            signed = True
        except LiveError as exc:
            profile = self._profile
            signed = None if self._signed_out is None else not self._signed_out
        if self.accounts is not None:
            summary = self.accounts.summary()
            signed = bool(int(summary.get("enabled") or 0) > 0 and int(summary.get("signed_out") or 0) < int(summary.get("enabled") or 0))
        self._profile = profile
        return self.status(admin=True) | {"version": version.get("version"), "signed_in": signed, "last_doctor": {"working": doctor.get("working", 0), "checked_at": doctor.get("checked_at"), "error": doctor.get("error")}}

    def check_download_admission(self, book_id: str, client: str, *, confirm: bool, reserve_slot: bool = True, client_limit: int | str | None = None, pending: int = 0, owner: str | None = None, wait: float = 0.0, should_stop: Callable[[], bool] | None = None) -> dict[str, Any]:
        """Decide whether a live download may run.

        With `reserve_slot=False` (the HTTP request) this only checks flags,
        confirmation, quota and the member's cap; another download in progress
        is *not* a refusal, because jobs queue in the serial live lane.
        `pending` is the member's already-queued live jobs, so queueing cannot
        exceed the cap.  With `reserve_slot=True` (the job worker) the slot is
        taken for `owner`, waiting up to `wait` seconds.
        """
        self._maybe_load_accounts()
        if not self.config.flags.get("downloads_enabled"):
            raise LiveError("disabled")
        validate_book_id(book_id)
        if not confirm:
            raise LiveError("confirm_required")
        book = self.cache.get_book(book_id)
        if book is None:
            raise LiveError("unknown_book")
        fetch = self.cache.get_fetch(book_id)
        if fetch and fetch.get("verified") and Path(fetch.get("path") or "").is_file():
            return {"book": book, "reused": True, "fetch": fetch}
        now = time.time()
        calls = self._client_downloads[client or "anonymous"]
        while calls and now - calls[0] >= 86400:
            calls.popleft()
        cap = self._client_cap(client_limit)
        if cap is not None and len(calls) + max(0, int(pending or 0)) >= cap:
            raise LiveError("client_cap")
        if self.accounts is not None:
            summary = self.accounts.summary()
            if summary["enabled"] <= 0:
                raise LiveError("signed_out")
            if summary["available"] <= 0:
                # Probe stale/unprobed slots once before declaring the pool
                # empty; this is also the post-reset recovery path.
                self.profile(refresh=True)
                summary = self.accounts.summary()
            if summary["available"] <= 0:
                if summary["signed_out"] >= summary["enabled"]:
                    raise LiveError("signed_out")
                raise LiveError("quota_exhausted")
        else:
            profile = self.profile(refresh=True)
            if profile.quota_known and (profile.daily_remaining or 0) <= 0:
                raise LiveError("quota_exhausted")
        if not reserve_slot:
            return {"book": book, "reused": False, "fetch": None}
        if not self.acquire_download_slot(owner, wait=wait, should_stop=should_stop):
            raise DownloadBusy()
        # Slot ownership transfers to the job worker; it is released there.
        calls.append(now)
        return {"book": book, "reused": False, "fetch": None}

    def _download_with_pool(self, book_id: str, stage: Path, progress_cb: Callable[[str], None] | None = None) -> tuple[Any, str, int | None]:
        """Run one download, rotating only on definitive pre-transfer rejections.

        A server quota message, a signed-out session, or a successful result is
        conclusive.  Timeouts, network failures and generic upstream failures
        are never rotated because the first attempt may have consumed quota or
        saved bytes.
        """
        tried: set[str] = set()
        last_exc: LiveError | None = None
        while True:
            try:
                account = self.accounts.pick(exclude=tried)
            except zlib_accounts.NoAccountsAvailable:
                raise last_exc or LiveError("quota_exhausted")
            started = time.monotonic()
            result = self._runner_for(account).run(
                ["download", book_id, "--dir", str(stage), "--json", "--no-embed"],
                self.config.download_timeout,
                progress_cb=progress_cb,
                stall_timeout=120,
            )
            elapsed = int((time.monotonic() - started) * 1000)
            code, stdout, stderr = result
            classification = classify_exit(code)
            if code == 0:
                self._network_success()
                self._signed_out = False
                self.accounts.mark_success(account.alias)
                try:
                    payload = json.loads(stdout)
                except (TypeError, ValueError, json.JSONDecodeError):
                    self.cache.event("download", duration_ms=elapsed, exit_class="bad_output", detail="invalid JSON")
                    raise LiveError("bad_output", member_message("protocol_mismatch"))
                self.cache.event("download", duration_ms=elapsed, exit_class="ok")
                return payload, stderr, elapsed
            if code == 1 and zlib_accounts.is_quota_error(stderr, code):
                self.accounts.mark_quota_hit(account.alias, stderr)
                self.cache.event("download", duration_ms=elapsed, exit_class="quota_exhausted", detail=stderr)
                tried.add(account.alias)
                last_exc = LiveError("quota_exhausted")
                continue
            if code == 3:
                self._signed_out = True
                self.accounts.mark_error(account.alias, "signed_out", stderr)
                self.cache.event("download", duration_ms=elapsed, exit_class="signed_out", detail=stderr)
                tried.add(account.alias)
                last_exc = LiveError("signed_out")
                continue
            if code == 4:
                self._network_failure()
                self.accounts.mark_error(account.alias, "network", stderr)
            else:
                self.accounts.mark_error(account.alias, classification, stderr)
            self.cache.event("download", duration_ms=elapsed, exit_class=classification, detail=stderr)
            raise LiveError(classification, retry_after=120 if classification == "network" else None)

    def download(self, book_id: str, stage_dir: str | os.PathLike[str], *, progress_cb: Callable[[str], None] | None = None, owner: str | None = None) -> dict[str, Any]:
        self._maybe_load_accounts()
        validate_book_id(book_id)
        stage = Path(stage_dir).resolve()
        stage.mkdir(parents=True, exist_ok=True)
        try:
            if self.accounts is not None:
                payload, stderr, duration = self._download_with_pool(book_id, stage, progress_cb)
            else:
                _, payload, stderr, duration = self._run_json("download", ["download", book_id, "--dir", str(stage), "--json", "--no-embed"], self.config.download_timeout, progress_cb=progress_cb, stall_timeout=120)
        except LiveError as exc:
            self.release_download_slot(owner)
            self.cache.remember_fetch(book_id, ambiguous=1 if exc.code == "timeout" else 0)
            raise
        try:
            if not isinstance(payload, Mapping) or str(payload.get("id")) != book_id:
                raise LiveError("bad_output", member_message("protocol_mismatch"))
            raw_path = Path(str(payload.get("path") or ""))
            resolved = raw_path.resolve(strict=True)
            resolved.relative_to(stage)
            if resolved.is_symlink() or not resolved.is_file():
                raise LiveError("verification_failed")
            size = resolved.stat().st_size
            reported_size = _number(payload.get("size"), integer=True)
            if size <= 0 or size > self.config.max_download_size or (reported_size is not None and int(reported_size) != size):
                raise LiveError("verification_failed")
            ext = resolved.name.lower()
            extension = next((item for item in sorted(ALLOWED_EXTENSIONS, key=len, reverse=True) if ext.endswith("." + item)), "")
            if not extension or not valid_magic(resolved, extension):
                raise LiveError("verification_failed")
            with resolved.open("rb") as stream:
                sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
            with resolved.open("rb") as stream:
                md5 = hashlib.file_digest(stream, "md5").hexdigest()
            result = {"id": book_id, "path": str(resolved), "name": _clean_text(payload.get("name"), 500), "size": size, "extension": extension, "sha256": sha256, "md5": md5, "duration_ms": duration}
            return result
        except (OSError, ValueError) as exc:
            if isinstance(exc, LiveError):
                raise
            raise LiveError("verification_failed", redact_text(exc)) from exc
        finally:
            self.release_download_slot(owner)


def valid_magic(path: Path, extension: str) -> bool:
    try:
        with path.open("rb") as stream:
            prefix = stream.read(16)
    except OSError:
        return False
    if extension == "pdf":
        return prefix.startswith(b"%PDF-")
    if extension in {"epub", "fb2.zip"}:
        return prefix.startswith(b"PK\x03\x04")
    if extension in {"mobi", "azw", "azw3"}:
        try:
            with path.open("rb") as stream:
                stream.seek(60)
                return stream.read(8) in {b"BOOKMOBI", b"TPZ0BOOK"}
        except OSError:
            return False
    if extension == "djvu":
        return prefix.startswith(b"AT&TFORM")
    if extension == "txt":
        return True
    return False


# Names used by integration code and tests that prefer the architecture memo's
# terminology.  Keeping aliases avoids coupling future consumers to one name.
SourceZAdapter = ZlibLive
SourceZCache = LiveCache
normalize_live_book = normalize_book
parse_size_bytes = parse_size

__all__ = [
    "ALLOWED_EXTENSIONS", "BOOK_ID_PATTERN", "BOOK_ID_RE", "Config", "DownloadBusy", "LiveBook", "LiveCache", "LiveDisabled", "LiveError", "Profile", "Runner", "SourceZAdapter", "SourceZCache", "ZlibLive", "classify_exit", "member_message", "normalize_book", "normalize_live_book", "normalize_query", "parse_size", "parse_size_bytes", "redact_text", "validate_book_id", "valid_magic",
]
