from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import unicodedata
from contextlib import closing

import httpx

from watchdog import Watched

DAY = 86400
MAX_PER_DAY = 24
CHOICES = {
    "tone": ("pale", "deep"),
    "face": ("serif", "grotesk"),
    "weight": ("regular", "bold"),
    "align": ("start", "end", "step"),
    "position": ("high", "middle", "low"),
    "scale": ("quiet", "display", "poster"),
}
BRIEF = (
    "Design a single-colour typographic book jacket. You receive only the shape of its text. "
    "Compose for its script, word lengths, title to byline ratio and negative space. "
    "Cloth hue, lettering, script-specific columns and fitting are local. Choose tone, title face, "
    "weight, alignment, vertical position and maximum scale. Step staggers successive title lines. "
    "Return only one JSON object with one choice per key: " + json.dumps(CHOICES)
)
BARE = (
    "i.kind='book' AND i.deleted_at IS NULL AND f.cover_key IS NULL AND COALESCE(c.width,0)=0 AND COALESCE(c.hidden,0)=0 "
    "AND NOT EXISTS (SELECT 1 FROM reading_shelf b WHERE b.user_id=r.user_id AND b.sha256=r.sha256 "
    "AND b.removed=0 AND json_extract(b.book,'$.look.own'))"
)
SOURCE = (
    " FROM jacket_requests r JOIN item_files f ON f.item_id=r.item_id AND f.sha256=r.sha256 "
    "JOIN items i ON i.id=f.item_id LEFT JOIN covers c ON c.sha256=r.sha256 "
)
SHOWN = (
    "SELECT r.user_id, r.sha256, d.design" + SOURCE + "JOIN jacket_designs d ON d.sha256=r.sha256 "
    "WHERE d.design IS NOT NULL AND " + BARE
)
WAITING = (
    "SELECT r.user_id, r.item_id, r.sha256, i.title, i.authors" + SOURCE +
    "JOIN users u ON u.id=r.user_id LEFT JOIN cover_searches s ON s.item_id=i.id "
    "WHERE u.status='active' AND (u.account_scope='library' OR EXISTS "
    "(SELECT 1 FROM product_access WHERE user_id=u.id AND product='library' AND status='granted')) "
    "AND (i.owner_id=u.id OR i.visibility='public' OR u.role='admin') "
    "AND EXISTS (SELECT 1 FROM reading_shelf b WHERE b.user_id=r.user_id AND b.sha256=r.sha256 AND b.removed=0) "
    "AND (c.status='none' OR (c.status IS NULL AND f.extension='txt')) AND (s.status IS NULL OR s.status='none') "
    "AND r.asked>:since AND " + BARE
)


def configured() -> bool:
    return all(os.environ.get(key, '').strip() and not os.environ[key].startswith('<') for key in ('BABEL_JACKET_MODEL', 'BABEL_LLM_API_KEY', 'BABEL_LLM_BASE_URL'))


def enabled(conn: sqlite3.Connection) -> bool:
    return configured() and bool(conn.execute("SELECT 1 FROM settings WHERE key='llm_enabled' AND value='true'").fetchone())


def request(conn: sqlite3.Connection, user: int, stored: sqlite3.Row) -> None:
    sha = stored["sha256"]
    if not enabled(conn) and not conn.execute("SELECT 1 FROM jacket_designs WHERE sha256=? AND design IS NOT NULL", (sha,)).fetchone():
        return
    conn.execute(
        "INSERT OR IGNORE INTO jacket_requests(user_id,item_id,sha256,asked) "
        "SELECT r.user_id, i.id, f.sha256, ? FROM reading_shelf r JOIN item_files f ON f.sha256=r.sha256 "
        "JOIN items i ON i.id=f.item_id LEFT JOIN covers c ON c.sha256=f.sha256 "
        "WHERE r.user_id=? AND r.sha256=? AND i.id=? AND f.extension IN ('txt','pdf','epub') AND " + BARE,
        (int(time.time()), user, sha, stored["item_id"]),
    )


def shape(text: str) -> dict:
    letters = [letter for letter in text[:256] if letter.isalpha()]
    return {
        "letters": len(letters),
        "words": [len(word) for word in text[:256].split()[:12]],
        "wide": sum(unicodedata.east_asian_width(letter) in ('W', 'F') for letter in letters),
        "rtl": any(unicodedata.bidirectional(letter) in ('R', 'AL') for letter in letters),
        "twoParts": ':' in text or '：' in text,
    }


def outline(row: sqlite3.Row) -> dict:
    authors = [author[:128] for author in json.loads(row["authors"])[:6] if isinstance(author, str)]
    return {"title": shape(row["title"] or ""), "byline": shape(' '.join(authors))}


def design(outline: dict) -> dict:
    payload = {
        "model": os.environ["BABEL_JACKET_MODEL"], "max_tokens": 160,
        "response_format": {"type": "json_object"}, "thinking": {"type": "disabled"},
        "messages": [{"role": "system", "content": BRIEF}, {"role": "user", "content": json.dumps(outline)}],
    }
    url = os.environ["BABEL_LLM_BASE_URL"].rstrip('/') + '/chat/completions'
    with httpx.stream('POST', url, headers={"Authorization": 'Bearer ' + os.environ["BABEL_LLM_API_KEY"]}, json=payload, timeout=30) as response:
        response.raise_for_status()
        data = bytearray()
        for block in response.iter_bytes(8192):
            data.extend(block)
            if len(data) > 16384:
                raise ValueError('Reply too large')
    return json.loads(json.loads(data)["choices"][0]["message"]["content"])


def run_one(conn: sqlite3.Connection, designer=design) -> bool:
    now = int(time.time())
    params = {"since": now - DAY}
    if not enabled(conn) or not conn.execute("SELECT 1 FROM jacket_requests WHERE asked>:since LIMIT 1", params).fetchone():
        return False
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT count(*) FROM jacket_designs WHERE started>:since", params).fetchone()[0] >= MAX_PER_DAY:
            return False
        row = conn.execute(WAITING + " AND NOT EXISTS (SELECT 1 FROM jacket_designs d WHERE d.sha256=r.sha256) ORDER BY r.asked LIMIT 1", params).fetchone()
        if not row:
            return False
        conn.execute("INSERT INTO jacket_designs(sha256,started) VALUES(?,?)", (row["sha256"], now))
        if not conn.execute(WAITING + " AND r.user_id=:user_id AND r.item_id=:item_id AND r.sha256=:sha256", {**params, **dict(row)}).fetchone():
            conn.execute("DELETE FROM jacket_designs WHERE sha256=?", (row["sha256"],))
            return True
    try:
        result = designer(outline(row))
    except (ValueError, TypeError, KeyError, IndexError, RecursionError, httpx.HTTPError):
        return True
    if not isinstance(result, dict) or set(result) != set(CHOICES) or any(result[key] not in options for key, options in CHOICES.items()):
        return True
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute(WAITING + " AND r.user_id=:user_id AND r.item_id=:item_id AND r.sha256=:sha256", {**params, **dict(row)}).fetchone()
        if enabled(conn) and current:
            conn.execute("UPDATE jacket_designs SET design=? WHERE sha256=?", (json.dumps(result), row["sha256"]))
    return True


class Lane(Watched):
    def __init__(self, server):
        super().__init__('jackets')
        self.server = server
        self.halt = threading.Event()

    def run(self) -> None:
        with closing(self.server.db()) as conn:
            while not self.halt.is_set():
                self.rest(self.halt, 1 if run_one(conn) else 10)

    def interrupt(self) -> None:
        self.halt.set()
