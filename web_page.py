from __future__ import annotations

import re
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urldefrag, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import net
import sg_tunnel

NAME = "SwarmhollerLibrary"
LARGEST, LARGEST_RULES = 5 * 1024**2, 512 * 1024
SECONDS, RULES_SECONDS = 15.0, 6.0
LONGEST_ADDRESS = 2000
RULES_KEPT, MOST_RULES = 3600.0, 200
AT_ONCE, WAIT_SECONDS, AGAIN_SECONDS = 2, 4.0, 1.5
SIGNS = {"too_large": re.compile(r"size limit|maximum file size|\(exit 63\)"), "busy": re.compile("worker is busy")}
HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,63}")

_places = threading.BoundedSemaphore(AT_ONCE)
_rules: dict[str, tuple[float, RobotFileParser]] = {}
_lock = threading.Lock()


class Refused(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def address_of(said: object) -> str:
    text = said.strip() if isinstance(said, str) else ""
    try:
        parts = urlsplit(urldefrag(text).url)
        host = (parts.hostname or "").encode("idna").decode("ascii").lower()
        port = parts.port
    except (ValueError, UnicodeError):
        raise Refused("no_address") from None
    if len(text) > LONGEST_ADDRESS or re.search(r"[\s\x00-\x1f\x7f\\]", text) or parts.scheme != "https" or parts.username is not None or port not in (None, 443) or not HOST.fullmatch(host):
        raise Refused("no_address")
    return urlunsplit(("https", host, parts.path or "/", parts.query, ""))


def _load(url: str, limit: int, deadline: float, check=None) -> tuple[str, bytes]:
    with tempfile.TemporaryDirectory(prefix="web-page-") as folder:
        path, is_busy = Path(folder) / "page", False
        while True:
            try:
                return net.fetch_https(url, path, limit, deadline, check), path.read_bytes()
            except net.Status as told:
                raise Refused("not_found" if told.status in ("404", "410") else "closed" if told.status[:1] == "4" else "no_answer") from None
            except (OSError, ValueError) as wrong:
                reason = next((reason for reason, sign in SIGNS.items() if sign.search(str(wrong))), "no_answer")
                if reason != "busy" or time.monotonic() + AGAIN_SECONDS >= deadline:
                    raise Refused("busy" if is_busy and isinstance(wrong, TimeoutError) else reason) from None
                is_busy = True
                time.sleep(AGAIN_SECONDS)


def rules_of(url: str, deadline: float) -> RobotFileParser:
    parts = urlsplit(url)
    with _lock:
        known = _rules.get(parts.netloc)
    if known and time.monotonic() - known[0] < RULES_KEPT:
        return known[1]
    rules = RobotFileParser()
    try:
        _, data = _load(urlunsplit(("https", parts.netloc, "/robots.txt", "", "")), LARGEST_RULES, min(deadline, time.monotonic() + RULES_SECONDS))
        rules.parse(data.decode("utf-8", "replace").lstrip("\ufeff").splitlines())
    except Refused as told:
        if told.reason not in ("not_found", "closed"):
            raise
        rules.parse([])
    with _lock:
        if len(_rules) >= MOST_RULES:
            _rules.clear()
        _rules[parts.netloc] = (time.monotonic(), rules)
    return rules


def fetch(said: object) -> tuple[str, bytes]:
    url = address_of(said)
    if not sg_tunnel.enabled():
        raise Refused("off")
    if not _places.acquire(timeout=WAIT_SECONDS):
        raise Refused("busy")
    try:
        deadline = time.monotonic() + SECONDS

        def check(address: str) -> None:
            if not rules_of(address_of(address), deadline).can_fetch(NAME, address):
                raise Refused("robots")

        return _load(url, LARGEST, deadline, check)
    finally:
        _places.release()
