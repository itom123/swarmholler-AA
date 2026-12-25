from __future__ import annotations

import gzip
import hashlib
import threading
from pathlib import Path
from typing import Mapping, NamedTuple

PACK_OVER = 1024


class Asset(NamedTuple):
    key: tuple[str, int, int]
    mark: str
    body: bytes
    packed: bytes


class Answer(NamedTuple):
    status: int
    body: bytes
    headers: dict[str, str]


def accepts_gzip(headers: Mapping[str, str]) -> bool:
    accept = (headers.get("Accept-Encoding") or "").lower().replace(" ", "")
    return "gzip" in accept and "gzip;q=0" not in accept


def pack(body: bytes, headers: Mapping[str, str]) -> tuple[bytes, dict[str, str]]:
    if len(body) < PACK_OVER or not accepts_gzip(headers):
        return body, {}
    return gzip.compress(body, compresslevel=5), {"Content-Encoding": "gzip", "Vary": "Accept-Encoding"}


class ServedPage:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._asset: Asset | None = None

    def _read(self, path: Path) -> Asset:
        stat = path.stat()
        key = (str(path), stat.st_mtime_ns, stat.st_size)
        with self._lock:
            if self._asset is None or self._asset.key != key:
                body = path.read_bytes()
                self._asset = Asset(key, hashlib.sha256(body).hexdigest()[:24], body, gzip.compress(body, compresslevel=9))
            return self._asset

    def answer(self, path: Path, headers: Mapping[str, str]) -> Answer:
        asset = self._read(path)
        packed = accepts_gzip(headers)
        etag = f'"{asset.mark}-gz"' if packed else f'"{asset.mark}"'
        shared = {"ETag": etag, "Vary": "Accept-Encoding"}
        known = {value.strip().removeprefix("W/") for value in (headers.get("If-None-Match") or "").split(",")}
        if etag in known:
            return Answer(304, b"", shared)
        return Answer(200, asset.packed if packed else asset.body, {**shared, "Content-Encoding": "gzip"} if packed else shared)
