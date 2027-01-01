from __future__ import annotations

import re
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parent
CACHE = "public, max-age=86400"
TOUCH = ("site-icons/apple-touch-icon.png", "image/png")
ICONS = {
    "/favicon.ico": ("site-icons/favicon.ico", "image/x-icon"),
    "/favicon.svg": ("babel/frontend/src/favicon.svg", "image/svg+xml"),
    "/apple-touch-icon.png": TOUCH,
    "/apple-touch-icon-precomposed.png": TOUCH,
}
GUIDE = re.compile(r"/guide/([a-z-]+\.webp)")


class Icon(NamedTuple):
    body: bytes
    mime: str


def find(path: str) -> Icon | None:
    picture = GUIDE.fullmatch(path)
    name, mime = (f"babel/guide/{picture[1]}", "image/webp") if picture else ICONS.get(path, ("", ""))
    if not name or not (ROOT / name).is_file():
        return None
    return Icon((ROOT / name).read_bytes(), mime)
