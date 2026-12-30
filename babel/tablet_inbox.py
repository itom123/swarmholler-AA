from __future__ import annotations

import base64
import binascii
import contextlib
import functools
import hashlib
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import zipfile
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

NAME = "tablet-inbox"
UUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
PAGE = rf"(?:{UUID}|\d{{1,5}})"
NOTE = re.compile(rf"/notes/({UUID}(?:\.(?:metadata|content|pagedata)|/{PAGE}(?:\.rm|-metadata\.json|/{UUID}\.(?:png|jpe?g))|\.highlights/{PAGE}\.json))")
BOOK = re.compile(rf"/books/({UUID}\.(pdf|epub))/([0-9a-f]{{64}})/(\d{{1,10}})/(ask|\d{{1,10}})")
RENDERING = re.compile(rf"/renderings/({UUID}\.pdf)/([0-9a-f]{{64}})/(\d{{1,9}})/(ask|\d{{1,9}})")
ROW = re.compile(rf"({UUID}) (pdf|epub) (\d{{1,10}}) (\d{{1,12}}) ([0-9a-f]{{64}})")
SUM = re.compile(r"[0-9a-f]{64}")
MEBIBYTE = 1024 * 1024
MOST_BODY = 16 * MEBIBYTE
MOST_LIST = MEBIBYTE
MOST_BOOK = 1024 * MEBIBYTE
MOST_RENDERING = 128 * MEBIBYTE
MOST_HELD = 20 * 1024 * MEBIBYTE
MOST_FILES = 200_000
MOST_A_DAY = 12 * 1024 * MEBIBYTE
LEAST_FREE = 20 * 1024 * MEBIBYTE
DAY = 24 * 3600
END_BYTES = 4096
PATIENCE_SECONDS = 60
OWNED = (
    "WITH RECURSIVE line(sha256, step) AS (SELECT ?1, 0 UNION SELECT e.next, step+1 FROM line JOIN file_editions e USING (sha256) WHERE step<100 "
    "UNION SELECT c.made, step+1 FROM line JOIN page_cuts c USING (sha256) WHERE step<100 AND c.made IS NOT NULL) "
    "SELECT 1 FROM line JOIN item_files f ON f.sha256=line.sha256 JOIN items i ON i.id=f.item_id WHERE i.owner_id=?2 LIMIT 1"
)
SETTLED = "SELECT 1 FROM remarkable_documents WHERE id=? AND status NOT IN ('waiting','scan','gone')"

_guard = threading.Lock()
_turns: dict[Path, threading.Lock] = defaultdict(threading.Lock)
_held: dict[Path, tuple[float, int, int]] = {}
_today: dict[Path, tuple[float, int]] = {}


class Inbox:
    def __init__(self, handler, conn: sqlite3.Connection, user_id: int, context):
        self.handler, self.conn, self.user_id, self.context = handler, conn, user_id, context
        self.root = context.DATA_DIR / NAME / str(int(user_id))

    def refuse(self, status: int, code: str, message: str) -> Exception:
        return self.context.ApiError(status, code, message)

    def body(self, limit: int) -> bytes:
        said = self.handler.headers.get("X-Sum") or ""
        if self.handler.headers.get("Transfer-Encoding") or not SUM.fullmatch(said):
            raise self.refuse(400, "invalid_request", "This request is not valid.")
        is_text = self.handler.headers.get("X-Encoding") == "base64"
        try:
            data = self.handler.read_body(4 * -(-limit // 3) if is_text else limit)
            data = base64.b64decode(data, validate=True) if is_text else data
        except binascii.Error:
            raise self.refuse(400, "invalid_request", "This request is not valid.") from None
        except TimeoutError:
            self.handler.close_connection = True
            raise self.refuse(408, "invalid_request", "The file did not arrive in time.") from None
        if hashlib.sha256(data).hexdigest() != said:
            raise self.refuse(400, "invalid_request", "The file did not arrive whole.")
        return data

    def make_room(self, size: int) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        now = time.monotonic()
        with _guard:
            at, held, files = _held.get(self.root, (0.0, 0, 0))
            if not at or now - at > 600:
                sizes = [path.stat().st_size for path in self.root.rglob("*") if path.is_file()]
                at, held, files = now, sum(sizes), len(sizes)
            began, sent = _today.get(self.root, (now, 0))
            began, sent = (now, 0) if now - began > DAY else (began, sent)
            if held + size > MOST_HELD or files + 1 > MOST_FILES or shutil.disk_usage(self.root).free - size < LEAST_FREE:
                raise self.refuse(507, "no_space", "There is no room for this file.")
            if sent + size > MOST_A_DAY:
                raise self.refuse(429, "rate_limited", "This tablet sent too much today.")
            _held[self.root], _today[self.root] = (at, held + size, files + 1), (began, sent + size)

    def put(self, name: str, data: bytes) -> None:
        self.make_room(len(data))
        place = self.root / name
        place.parent.mkdir(parents=True, exist_ok=True)
        handle, made = tempfile.mkstemp(dir=place.parent, prefix=".arriving-")
        try:
            with os.fdopen(handle, "wb") as out:
                out.write(data)
            os.replace(made, place)
        finally:
            Path(made).unlink(missing_ok=True)

    def has(self, document: str, sha256: str) -> bool:
        return self.conn.execute(OWNED, (sha256, self.user_id)).fetchone() is not None or self.conn.execute(SETTLED, (document,)).fetchone() is not None

    def originals(self) -> str:
        data = self.body(MOST_LIST)
        rows = [ROW.fullmatch(line) for line in data.decode("ascii", "replace").splitlines()]
        if not all(rows) or any(int(row[4]) > time.time() + DAY for row in rows):
            raise self.refuse(400, "invalid_request", "This request is not valid.")
        self.put("originals.txt", data)
        seen, wanted = set(), []
        for row in rows:
            if row[5] in seen or int(row[3]) > MOST_BOOK or self.is_here(f"{row[1]}.{row[2]}", int(row[3])) or self.has(row[1], row[5]):
                continue
            seen.add(row[5])
            wanted.append(f"{row[1]}.{row[2]}")
        return "".join(f"{name}\n" for name in wanted)

    def documents(self) -> str:
        data = self.body(MOST_LIST)
        lines = data.decode("ascii", "replace").splitlines()
        if not lines or not all(re.fullmatch(UUID, line) for line in lines):
            raise self.refuse(400, "invalid_request", "This request is not valid.")
        self.put("documents.txt", data)
        return "ok\n"

    def is_here(self, name: str, size: int) -> bool:
        with contextlib.suppress(FileNotFoundError):
            return (self.root / "books" / name).stat().st_size == size
        return False

    def book(self, name: str, kind: str, sha256: str, size: int, at: str) -> str:
        return self.piece(self.root / "books" / name, kind, sha256, size, at, MOST_BOOK, lambda: self.has(name[:36], sha256))

    def rendering(self, name: str, sha256: str, size: int, at: str) -> str:
        return self.piece(self.root / "renderings" / name, "pdf", sha256, size, at, MOST_RENDERING, lambda: False)

    def piece(self, place: Path, kind: str, sha256: str, size: int, at: str, most: int, is_known: Callable[[], bool]) -> str:
        data = self.body(MOST_BODY)
        if not 0 < size <= most or at == "ask" and data:
            raise self.refuse(400, "invalid_request", "This request is not valid.")
        part = self.root / "parts" / f"{place.name}.{sha256}"
        if is_known() or place.is_file() and sum_of(place) == sha256:
            part.unlink(missing_ok=True)
            return "have\n"
        there = part.stat().st_size if part.is_file() else 0
        if at == "ask":
            if there % MEBIBYTE or there > size:
                with part.open("r+b") as out:
                    out.truncate(0 if there > size else there - there % MEBIBYTE)
                there = part.stat().st_size
            if there < size:
                return f"{there}\n"
        else:
            if int(at) != there or not data or there + len(data) > size or len(data) % MEBIBYTE and there + len(data) != size:
                raise self.refuse(409, "changed", "This part does not continue the file.")
            self.make_room(len(data))
            part.parent.mkdir(parents=True, exist_ok=True)
            with part.open("ab") as out:
                out.write(data)
            there += len(data)
        if there < size:
            return f"{there}\n"
        if sum_of(part) != sha256 or not is_whole(part, kind):
            part.unlink(missing_ok=True)
            raise self.refuse(400, "invalid_request", "The file did not arrive whole.")
        place.parent.mkdir(parents=True, exist_ok=True)
        os.replace(part, place)
        return "have\n"

    def answer(self, path: str) -> str:
        with _guard:
            turn = _turns[self.root]
        usual = self.handler.connection.gettimeout()
        self.handler.connection.settimeout(PATIENCE_SECONDS)
        if not turn.acquire(blocking=False):
            self.handler.close_connection = True
            raise self.refuse(429, "rate_limited", "This tablet is sending already.")
        is_done = False
        try:
            said = self.take(path)
            is_done = True
            return said
        finally:
            if is_done:
                self.handler.connection.settimeout(usual)
            else:
                self.handler.close_connection = True
            turn.release()

    def take(self, path: str) -> str:
        if path == "/originals":
            return self.originals()
        if path == "/documents":
            return self.documents()
        if note := NOTE.fullmatch(path):
            self.put(f"notes/{note[1]}", self.body(MOST_BODY))
            return "ok\n"
        if book := BOOK.fullmatch(path):
            return self.book(book[1], book[2], book[3], int(book[4]), book[5])
        if rendering := RENDERING.fullmatch(path):
            return self.rendering(rendering[1], rendering[2], int(rendering[3]), rendering[4])
        raise self.refuse(404, "not_found", "Nothing here.")


def sum_of(path: Path) -> str:
    said = path.stat()
    return _sum(str(path), said.st_size, said.st_mtime_ns, said.st_ino)


@functools.lru_cache(maxsize=512)
def _sum(path: str, _size: int, _changed: int, _file: int) -> str:
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def is_whole(path: Path, kind: str) -> bool:
    with path.open("rb") as stream:
        if kind == "epub":
            return zipfile.is_zipfile(stream)
        stream.seek(max(0, path.stat().st_size - END_BYTES))
        return b"%%EOF" in stream.read()
