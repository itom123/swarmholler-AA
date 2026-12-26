from __future__ import annotations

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


class Icon(NamedTuple):
    body: bytes
    mime: str


def find(path: str) -> Icon | None:
    if path not in ICONS:
        return None
    name, mime = ICONS[path]
    return Icon((ROOT / name).read_bytes(), mime)
