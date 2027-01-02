from __future__ import annotations

import contextlib
import json
import os
from collections.abc import Container
from pathlib import Path

FOLDER = "page-texts"


def file_of(data: Path, sha256: str) -> Path:
    return Path(data) / FOLDER / f"{sha256}.json"


def keep(data: Path, sha256: str, texts: dict[int, str]) -> None:
    target = file_of(data, sha256)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    part.write_text(json.dumps(texts, ensure_ascii=False), encoding="utf-8")
    os.replace(part, target)


def put_in(data: Path, sha256: str, pages: list[str]) -> list[str]:
    try:
        better = json.loads(file_of(data, sha256).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return pages
    return [better.get(str(number), page) for number, page in enumerate(pages)]


def sweep(data: Path, here: Container[str]) -> None:
    for path in (Path(data) / FOLDER).glob("*.json"):
        if path.stem not in here:
            with contextlib.suppress(OSError):
                path.unlink()
