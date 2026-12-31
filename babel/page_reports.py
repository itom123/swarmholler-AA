from __future__ import annotations

import json
import math
import os
import sqlite3
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any

from translator import LANGUAGES

MAX_PAGES, MAX_PAGES_BYTES = 60, 64 * 1024
MAX_PICTURE_BYTES, LARGEST_SIDE = 200 * 1024, 4000
MAX_FILES, MAX_PICTURES = 2000, 200
DAY = 24 * 60 * 60
DAILY = {"page": 300, "picture": 40}
LAYOUTS, SHAPES = ("place", "both"), ("phone", "desk")
COUNTS = ("lines", "touching", "giant", "tiny", "outside", "lost")
MOST = 10_000
FRAMES, TABLES, SCAN = (0xC0, 0xC1, 0xC2), (0xDB, 0xC4, 0xDD), 0xDA

_door = threading.Lock()
_sent: dict[tuple[int, str], deque[float]] = {}


def enabled() -> bool:
    return os.environ.get("BABEL_POLICE", "on").lower() != "off"


def watch_of(connection: sqlite3.Connection, item: str) -> str:
    row = connection.execute("SELECT i.visibility, u.role FROM items i JOIN users u ON u.id=i.owner_id WHERE i.id=? AND i.deleted_at IS NULL", (item,)).fetchone()
    return "full" if row and (row[0] == "public" or row[1] == "admin") else "none"


def whole(value: Any, least: int = 0) -> bool:
    return type(value) is int and least <= value <= MOST


def sighting_of(row: dict[str, Any]) -> dict[str, Any]:
    numbers = row.get("numbers")
    is_right = whole(row.get("page"), 1) and row.get("to") in LANGUAGES and row.get("layout") in LAYOUTS and row.get("shape") in SHAPES and isinstance(numbers, dict)
    if not is_right or not all(whole(numbers.get(name, 0)) for name in COUNTS):
        raise ValueError("invalid_sighting")
    left = numbers.get("left", 0)
    if isinstance(left, bool) or not isinstance(left, (int, float)) or not math.isfinite(left) or not 0 <= left <= 1:
        raise ValueError("invalid_sighting")
    return {**{name: row[name] for name in ("item", "sha256", "page", "to", "layout", "shape")}, "numbers": {name: numbers.get(name, 0) for name in (*COUNTS, "left")}}


def count(member: int, kind: str, amount: int) -> None:
    now = time.time()
    with _door:
        times = _sent.setdefault((member, kind), deque())
        while times and now - times[0] > DAY:
            times.popleft()
        if len(times) + amount > DAILY[kind]:
            raise ValueError("too_many_rate")
        times.extend([now] * amount)


def make_room(folder: Path) -> None:
    pictures = sorted(folder.glob("*.jpg"), key=lambda path: path.stat().st_mtime)
    papers = sorted(folder.glob("*.json"), key=lambda path: path.stat().st_mtime)
    for path in [*pictures[: max(0, len(pictures) - MAX_PICTURES + 1)], *papers[: max(0, len(papers) - MAX_FILES + 1)]]:
        path.with_suffix(".jpg").unlink(missing_ok=True)
        path.with_suffix(".json").unlink(missing_ok=True)


def put(data_dir: Path, sighting: dict[str, Any], picture: bytes = b"") -> None:
    folder = data_dir / "police" / "inbox"
    folder.mkdir(parents=True, exist_ok=True)
    with _door:
        make_room(folder)
        path = folder / f"{uuid.uuid4().hex}.json"
        for target, content in ((path.with_suffix(".jpg"), picture), (path, json.dumps(sighting, separators=(",", ":")).encode())):
            if content:
                target.with_suffix(".tmp").write_bytes(content)
                os.replace(target.with_suffix(".tmp"), target)


def plain(data: bytes) -> bytes:
    kept, at, is_framed = [data[:2]], 2, False
    while data[:2] == b"\xff\xd8" and data[at:at + 1] == b"\xff" and at + 4 <= len(data):
        mark, size = data[at + 1], int.from_bytes(data[at + 2:at + 4], "big")
        part = data[at:at + 2 + size]
        if size < 2 or len(part) != size + 2:
            break
        if mark in FRAMES:
            sides = int.from_bytes(part[5:7], "big"), int.from_bytes(part[7:9], "big")
            is_framed = 0 < min(sides) and max(sides) <= LARGEST_SIDE
        end = data.find(b"\xff\xd9", at)
        if mark == SCAN and is_framed and end > 0:
            return b"".join(kept) + data[at:end + 2]
        if mark in (*FRAMES, *TABLES):
            kept.append(part)
        at += len(part)
    raise ValueError("invalid_picture")


def accept_pages(data_dir: Path, member: int, rows: list[dict[str, Any]]) -> None:
    sightings = [sighting_of(row) for row in rows]
    count(member, "page", len(sightings))
    for sighting in sightings:
        put(data_dir, sighting)


def accept_picture(data_dir: Path, member: int, row: dict[str, Any], data: bytes) -> None:
    sighting, picture = sighting_of(row), plain(data)
    count(member, "picture", 1)
    put(data_dir, sighting, picture)
