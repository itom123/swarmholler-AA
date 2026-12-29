from __future__ import annotations

import functools
import sqlite3
from pathlib import Path
from typing import NamedTuple

KEPT = "uncut-originals"
NEAR = 1.5
BEFORE = (
    "WITH RECURSIVE line(sha256, step) AS (SELECT ?1, 0 UNION SELECT e.sha256, step+1 FROM line JOIN file_editions e ON e.next=line.sha256 WHERE step<20 "
    "UNION SELECT c.sha256, step+1 FROM line JOIN page_cuts c ON c.made=line.sha256 WHERE step<20) SELECT DISTINCT sha256 FROM line WHERE step>0"
)
Box = tuple[float, float, float, float]


class Sheet(NamedTuple):
    box: Box
    rotation: int


def sheets_in(path: Path) -> list[Sheet]:
    from pypdf import PdfReader

    with path.open("rb") as stream:
        found = []
        for page in PdfReader(stream, strict=False).pages:
            crop, media = tuple(map(float, page.cropbox)), tuple(map(float, page.mediabox))
            box = (max(crop[0], media[0]), max(crop[1], media[1]), min(crop[2], media[2]), min(crop[3], media[3]))
            found.append(Sheet(box if box[0] < box[2] and box[1] < box[3] else media, page.rotation % 360))
        return found


def is_near(one: Box, two: Box) -> bool:
    return all(abs(a - b) <= NEAR for a, b in zip(one, two, strict=True))


def matched(before: list[Sheet], now: list[Sheet]) -> dict[int, list[int]] | None:
    found, at = {}, 0
    for number, sheet in enumerate(before, 1):
        here = now[at:at + 2]
        if not here or here[0].rotation != sheet.rotation:
            return None
        if is_near(here[0].box, sheet.box):
            found[number] = [at + 1]
        elif len(here) == 2 and here[1].rotation == sheet.rotation and is_near(
                tuple(pick(a, b) for pick, a, b in zip((min, min, max, max), here[0].box, here[1].box, strict=True)), sheet.box):
            found[number] = [at + 1, at + 2]
        else:
            return None
        at += len(found[number])
    return found if at == len(now) else None


@functools.lru_cache(maxsize=128)
def _pair(before: str, now: str, _mark: tuple[int, int]) -> tuple[dict[int, list[int]], list[Sheet]] | None:
    try:
        old, new = sheets_in(Path(before)), sheets_in(Path(now))
    except Exception:
        return None
    pages = matched(old, new)
    return None if pages is None else (pages, old)


def earlier(conn: sqlite3.Connection, data: Path, sha256: str, place: Path) -> dict[str, tuple[dict[int, list[int]], list[Sheet]]]:
    found = {}
    for (before,) in conn.execute(BEFORE, (sha256,)):
        kept = data / KEPT / f"{before}.pdf"
        if kept.is_file() and place.is_file() and (pair := _pair(str(kept), str(place), (place.stat().st_size, place.stat().st_mtime_ns))):
            found[before] = pair
    return found
