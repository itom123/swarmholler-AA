from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import sqlite3
import subprocess
import threading
import time
from contextlib import closing
from pathlib import Path

import closed_browser
import covers
import jacket_studio
import traffic
from watchdog import Watched

FOLDER = "jackets"
DAY = 86400
MOST_A_DAY = 12
MOST_ATTEMPTS = 3
WAIT_SECONDS = 600
AWAY_SECONDS = 1800
LOOK_SECONDS = 10
NEWER_SECONDS = 2
NEIGHBOURS = 12
MOST_LETTERS = 160
RECIPE = 1
VISIBLE = "EXISTS (SELECT 1 FROM covers v WHERE v.sha256=r.sha256 AND v.width IS NOT NULL AND v.hidden=0)"
BARE = (
    f"SELECT DISTINCT r.user_id, r.sha256 FROM reading_shelf r WHERE r.removed=0 AND NOT {VISIBLE} AND NOT EXISTS "
    "(SELECT 1 FROM reading_shelf o WHERE o.user_id=r.user_id AND o.sha256=r.sha256 AND o.removed=0 AND json_extract(o.book,'$.look.own') "
    "AND coalesce(json_extract(o.book,'$.look.coverMode'),'')<>'image')"
)
MADE = "SELECT key, width, height, tint, tried_at FROM jackets WHERE width IS NOT NULL"
WAITING = (
    f"SELECT b.user_id, i.* FROM ({BARE}) b JOIN users u ON u.id=b.user_id JOIN item_files f ON f.sha256=b.sha256 JOIN items i ON i.id=f.item_id "
    "LEFT JOIN covers c ON c.sha256=b.sha256 LEFT JOIN cover_searches s ON s.item_id=i.id "
    "WHERE i.deleted_at IS NULL AND i.metadata_state NOT IN ('queued','enriching') AND (i.owner_id=u.id OR i.visibility='public' OR u.role='admin') AND u.status='active' "
    "AND (u.account_scope='library' OR EXISTS (SELECT 1 FROM product_access p WHERE p.user_id=u.id AND p.product='library' AND p.status='granted')) "
    "AND (c.status IN ('none','failed') OR c.hidden=1 OR c.sha256 IS NULL AND f.extension='txt') AND (s.status IS NULL OR s.status='none' OR c.hidden=1) "
    "ORDER BY i.created_at DESC, i.id, b.user_id"
)
CLAIM = (
    "INSERT INTO jackets(key,attempts,tried_at) VALUES(:key,1,:now) ON CONFLICT(key) DO UPDATE SET attempts=attempts+1, tried_at=:now "
    "WHERE width IS NULL AND attempts<:most AND tried_at<=:now-:wait*attempts"
)


def model() -> str:
    return os.environ.get("BABEL_JACKET_MODEL", "").strip() or "claude-opus-5-6"


def is_on() -> bool:
    return os.environ.get("BABEL_JACKETS", "1") != "0" and jacket_studio.program() is not None and closed_browser.program() is not None


def allowed(conn: sqlite3.Connection) -> bool:
    return bool(conn.execute("SELECT 1 FROM settings WHERE key='llm_enabled' AND value='true'").fetchone())


def _known(item: dict, field: str):
    suggested = (item.get("suggestion") or {}).get("fields") or {}
    return item["meta"].get(field) or suggested.get(field)


def _listed(value) -> list[str]:
    return [str(one) for one in value if one] if isinstance(value, list) else [str(value)] if value else []


def title_of(item: dict) -> str:
    return " ".join(str(_known(item, "title") or "").split())


def key_of(item: dict) -> str:
    told = [RECIPE, item["file"]["sha256"], title_of(item), _listed(_known(item, "authors"))]
    return hashlib.sha256(json.dumps(told, ensure_ascii=False).encode("utf-8", "replace")).hexdigest()


def order_for(item: dict) -> dict:
    told = {name: _known(item, name) for name in ("language", "year", "publisher", "subjects", "keywords")}
    told["keywords"] = [word for word in _listed(told["keywords"]) if word != "excerpt"]
    return {"title": title_of(item), "authors": _listed(_known(item, "authors")), "kind": "book" if item["kind"] == "book" else "paper", **{name: value for name, value in told.items() if value}}


def shown(row: sqlite3.Row) -> dict:
    return {"width": row["width"], "height": row["height"], "tint": row["tint"], "version": f"{row['key'][:16]}-{row['tried_at']}"}


def file_of(data: Path, key: str, width: int) -> Path:
    return data / FOLDER / f"{key}-{width}.webp"


def of_item(conn: sqlite3.Connection, user_id: int, item: dict) -> sqlite3.Row | None:
    if item["file"]["cover"] or not conn.execute(f"SELECT 1 FROM ({BARE}) WHERE user_id=? AND sha256=?", (user_id, item["file"]["sha256"])).fetchone():
        return None
    return conn.execute(f"{MADE} AND key=?", (key_of(item),)).fetchone()


def read(data: Path, row: sqlite3.Row, width: int) -> bytes | None:
    for one in sorted((one for one in covers.WIDTHS if one <= width), reverse=True):
        with contextlib.suppress(OSError):
            return file_of(data, row["key"], one).read_bytes()
    return None


def drawing_of(data: Path, key: str) -> Path:
    return data / FOLDER / f"{key}.svg"


def keep(data: Path, key: str, made: dict) -> None:
    (data / FOLDER).mkdir(parents=True, exist_ok=True)
    pictures = {file_of(data, key, width): base64.b64decode(picture) for width, picture in made["pictures"]}
    for target, content in {drawing_of(data, key): made["drawing"].encode("utf-8"), **pictures}.items():
        part = target.with_suffix(".part")
        part.write_bytes(content)
        os.replace(part, target)


def drawn_before(data: Path, key: str, order: dict) -> dict | None:
    try:
        drawing = jacket_studio.cleaned(drawing_of(data, key).read_text(encoding="utf-8"), order["title"], order["authors"])
    except (OSError, ValueError):
        return None
    return {**jacket_studio.finished(drawing), "drawing": drawing}


def take_new_drawings(conn: sqlite3.Connection, data: Path) -> None:
    for key, in conn.execute("SELECT key FROM jackets WHERE width IS NOT NULL").fetchall():
        with contextlib.suppress(OSError):
            if drawing_of(data, key).stat().st_mtime > file_of(data, key, covers.WIDTHS[0]).stat().st_mtime + NEWER_SECONDS:
                conn.execute("UPDATE jackets SET width=NULL, attempts=0, tried_at=0 WHERE key=?", (key,))
                conn.commit()


def nearby(conn: sqlite3.Connection) -> list[str]:
    return [f"#{tint}" for tint, in conn.execute("SELECT tint FROM jackets WHERE width IS NOT NULL ORDER BY tried_at DESC LIMIT ?", (NEIGHBOURS,))]


def next_order(server, conn: sqlite3.Connection) -> tuple[str, dict] | None:
    now = int(time.time())
    if conn.execute("SELECT count(*) FROM jackets WHERE tried_at>?", (now - DAY,)).fetchone()[0] >= MOST_A_DAY:
        return None
    for row in conn.execute(WAITING).fetchall():
        item = server.item_for(conn, {"id": row["user_id"]}, row)
        if not 0 < len(title_of(item)) <= MOST_LETTERS:
            continue
        if not traffic.may_begin():
            return None
        key = key_of(item)
        taken = conn.execute(CLAIM, {"key": key, "now": now, "most": MOST_ATTEMPTS, "wait": WAIT_SECONDS}).rowcount
        conn.commit()
        if taken:
            return key, order_for(item)
    return None


@traffic.one_piece
def run_one(server, conn: sqlite3.Connection, designer) -> bool:
    take_new_drawings(conn, server.DATA_DIR)
    found = next_order(server, conn) if allowed(conn) else None
    if not found:
        return False
    key, order = found
    try:
        made = drawn_before(server.DATA_DIR, key, order) or designer(order, nearby(conn))
        keep(server.DATA_DIR, key, made)
        conn.execute("UPDATE jackets SET width=?, height=?, tint=?, error=NULL WHERE key=?", (made["width"], made["height"], made["tint"], key))
        said = "is designed"
    except (jacket_studio.Away, closed_browser.NoBrowser) as reason:
        conn.execute("UPDATE jackets SET attempts=attempts-1, tried_at=0, error=? WHERE key=?", (str(reason)[:300], key))
        conn.commit()
        raise
    except (ValueError, KeyError, OSError, closed_browser.Trouble, jacket_studio.cover_make.NoCover, subprocess.SubprocessError) as problem:
        said = f"failed: {type(problem).__name__}: {problem}"[:300]
        conn.execute("UPDATE jackets SET error=? WHERE key=?", (said, key))
    conn.commit()
    print(f"jacket {key[:8]} {said}", flush=True)
    return True


class Lane(Watched):
    def __init__(self, server):
        super().__init__("jackets")
        self.server = server
        self.halt = threading.Event()
        self.studio = jacket_studio.Studio(model(), self.beat)

    def run(self) -> None:
        with closing(self.server.db()) as conn:
            while not self.halt.is_set():
                self.beat()
                try:
                    if run_one(self.server, conn, self.studio.design):
                        continue
                    self.rest(self.halt, LOOK_SECONDS)
                except (jacket_studio.Away, closed_browser.NoBrowser) as reason:
                    print(f"jackets wait {AWAY_SECONDS}s: {reason}", flush=True)
                    self.rest(self.halt, AWAY_SECONDS)
                except sqlite3.OperationalError as problem:
                    conn.rollback()
                    print(f"jackets wait {LOOK_SECONDS}s: {problem}", flush=True)
                    self.rest(self.halt, LOOK_SECONDS)

    def interrupt(self) -> None:
        self.halt.set()
        self.studio.interrupt()
