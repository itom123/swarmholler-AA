from __future__ import annotations

import contextlib
import json
import os
import re
import sqlite3
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

sys.path.append(str(Path(__file__).resolve().parent.parent))

from data_home import data_root  # noqa: E402
from repository_copy import Commit, Copy, Remote  # noqa: E402

DATABASE = "repositories.sqlite3"
DEFAULT_ROOT = r"G:\Repository Backups"
BRANCH_RULES = ("main", "all", "chosen")
RELEASE_RULES = ("none", "latest", "all")
KEEP_DAYS = (0, 90, 365)
DEFAULTS = {"new_repositories": True, "branches": "main", "releases": "latest", "keep_days": 0}
SCHEMA = """
CREATE TABLE IF NOT EXISTS repositories (
  id               INTEGER PRIMARY KEY,
  owner            TEXT NOT NULL,
  name             TEXT NOT NULL,
  description      TEXT NOT NULL DEFAULT '',
  folder           TEXT NOT NULL UNIQUE,
  private          INTEGER NOT NULL DEFAULT 0,
  fork             INTEGER NOT NULL DEFAULT 0,
  archived         INTEGER NOT NULL DEFAULT 0,
  default_branch   TEXT NOT NULL DEFAULT '',
  on_github        TEXT NOT NULL DEFAULT 'yes' CHECK (on_github IN ('yes', 'gone', 'moved')),
  missed           INTEGER NOT NULL DEFAULT 0,
  pushed_at        INTEGER NOT NULL DEFAULT 0,
  added_at         INTEGER NOT NULL,
  wanted           INTEGER NOT NULL DEFAULT 1 CHECK (wanted IN (0, 1)),
  branch_rule      TEXT CHECK (branch_rule IN ('main', 'all', 'chosen')),
  release_rule     TEXT CHECK (release_rule IN ('none', 'latest', 'all')),
  due              INTEGER NOT NULL DEFAULT 1,
  busy             INTEGER NOT NULL DEFAULT 0,
  github_kb        INTEGER NOT NULL DEFAULT 0,
  state            TEXT NOT NULL DEFAULT 'waiting' CHECK (state IN ('waiting', 'copying', 'ready', 'failed')),
  share            REAL NOT NULL DEFAULT 0,
  attempts         INTEGER NOT NULL DEFAULT 0,
  next_try_at      INTEGER NOT NULL DEFAULT 0,
  error            TEXT,
  failing_since    INTEGER,
  copied_at        INTEGER,
  changed_at       INTEGER,
  checked_at       INTEGER,
  repaired_at      INTEGER,
  size_bytes       INTEGER NOT NULL DEFAULT 0,
  submodules       INTEGER NOT NULL DEFAULT 0,
  large_files      INTEGER NOT NULL DEFAULT 0,
  wiki_at          INTEGER NOT NULL DEFAULT 0,
  talk_mark        TEXT NOT NULL DEFAULT '',
  talk_saved       TEXT NOT NULL DEFAULT '',
  issues           INTEGER NOT NULL DEFAULT 0,
  pulls            INTEGER NOT NULL DEFAULT 0,
  release_mark     TEXT NOT NULL DEFAULT '',
  release_saved    TEXT NOT NULL DEFAULT '',
  releases         INTEGER NOT NULL DEFAULT 0,
  extras_error     TEXT,
  extras_try_at    INTEGER NOT NULL DEFAULT 0,
  extras_attempts  INTEGER NOT NULL DEFAULT 0,
  remove           INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS branches (
  repository_id  INTEGER NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
  name           TEXT NOT NULL,
  github_tip     TEXT,
  tip            TEXT,
  chosen         INTEGER NOT NULL DEFAULT 0,
  subject        TEXT NOT NULL DEFAULT '',
  author         TEXT NOT NULL DEFAULT '',
  committed_at   INTEGER,
  PRIMARY KEY (repository_id, name)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS snapshots (
  id             INTEGER PRIMARY KEY,
  repository_id  INTEGER NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
  branch         TEXT NOT NULL,
  commit_id      TEXT NOT NULL,
  subject        TEXT NOT NULL DEFAULT '',
  author         TEXT NOT NULL DEFAULT '',
  committed_at   INTEGER,
  seen_at        INTEGER NOT NULL,
  reason         TEXT NOT NULL CHECK (reason IN ('first', 'moved', 'rewritten', 'back'))
);
CREATE INDEX IF NOT EXISTS snapshots_newest ON snapshots(repository_id, seen_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS snapshots_commit ON snapshots(repository_id, commit_id);

CREATE TABLE IF NOT EXISTS kept_versions (
  repository_id  INTEGER NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
  ref            TEXT NOT NULL,
  kind           TEXT NOT NULL,
  name           TEXT NOT NULL,
  commit_id      TEXT NOT NULL,
  subject        TEXT NOT NULL DEFAULT '',
  author         TEXT NOT NULL DEFAULT '',
  committed_at   INTEGER,
  kept_at        INTEGER NOT NULL,
  reason         TEXT NOT NULL CHECK (reason IN ('replaced', 'deleted', 'left')),
  PRIMARY KEY (repository_id, ref)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS choices (
  name   TEXT PRIMARY KEY,
  value  TEXT NOT NULL CHECK (json_valid(value))
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS keeper (
  id             INTEGER PRIMARY KEY CHECK (id = 1),
  seen_at        INTEGER NOT NULL DEFAULT 0,
  started_at     INTEGER NOT NULL DEFAULT 0,
  root           TEXT NOT NULL DEFAULT '',
  free_bytes     INTEGER,
  trouble        TEXT,
  trouble_since  INTEGER,
  listed_at      INTEGER,
  compared_at    INTEGER
);
INSERT OR IGNORE INTO keeper(id) VALUES (1);
"""


def now_ms() -> int:
    return int(time.time() * 1000)


def root_of(data: Path) -> Path:
    if place := os.environ.get("BABEL_REPOSITORIES_ROOT", "").strip():
        return Path(place)
    is_real = Path(data).resolve() == (data_root() / "babel" / "data").resolve()
    return Path(DEFAULT_ROOT) if is_real else Path(data) / "repositories"


def connect(data: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(Path(data) / DATABASE), timeout=20, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=20000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def create(data: Path) -> None:
    Path(data).mkdir(parents=True, exist_ok=True)
    with contextlib.closing(connect(data)) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(f"BEGIN IMMEDIATE;{SCHEMA}COMMIT;")


def is_made(data: Path) -> bool:
    return (Path(data) / DATABASE).is_file()


@contextlib.contextmanager
def writing(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.rollback()
        raise
    conn.commit()


def choices(conn: sqlite3.Connection) -> dict[str, Any]:
    return {**DEFAULTS, **{row["name"]: json.loads(row["value"]) for row in conn.execute("SELECT name, value FROM choices") if row["name"] in DEFAULTS}}


def choose(conn: sqlite3.Connection, name: str, value: Any) -> None:
    allowed = {"new_repositories": (True, False), "branches": ("main", "all"), "releases": RELEASE_RULES, "keep_days": KEEP_DAYS}[name]
    if not any(value is option or (type(value) is type(option) and value == option) for option in allowed):
        raise ValueError(name)
    conn.execute("INSERT INTO choices(name, value) VALUES(?, ?) ON CONFLICT(name) DO UPDATE SET value=excluded.value", (name, json.dumps(value)))
    if name == "branches":
        conn.execute("UPDATE repositories SET due=1, next_try_at=0 WHERE branch_rule IS NULL")
    if name == "releases":
        conn.execute("UPDATE repositories SET release_saved='', extras_try_at=0 WHERE release_rule IS NULL")


@dataclass(frozen=True)
class Listed:
    id: int
    owner: str
    name: str
    description: str
    private: bool
    fork: bool
    archived: bool
    default_branch: str
    pushed_at: int
    kilobytes: int = 0


def folder_name(name: str, number: int) -> str:
    plain = re.sub(r"[^\w.-]+", "-", name).strip(".-")[:80] or "repository"
    return f"{plain}.{number}"


def note_listed(conn: sqlite3.Connection, entry: Listed) -> bool:
    known = conn.execute("SELECT * FROM repositories WHERE id=?", (entry.id,)).fetchone()
    said = {
        "owner": entry.owner, "name": entry.name, "description": entry.description, "private": int(entry.private), "fork": int(entry.fork),
        "archived": int(entry.archived), "default_branch": entry.default_branch, "pushed_at": entry.pushed_at, "github_kb": entry.kilobytes, "on_github": "yes", "missed": 0,
    }
    if known is None:
        said.update(id=entry.id, folder=folder_name(entry.name, entry.id), added_at=now_ms(), wanted=int(choices(conn)["new_repositories"]))
        conn.execute(f"INSERT INTO repositories({','.join(said)}) VALUES({','.join('?' * len(said))})", tuple(said.values()))
        return True
    changed = {name: value for name, value in said.items() if known[name] != value}
    if not changed:
        return False
    if changed.keys() & {"pushed_at", "default_branch", "on_github", "owner", "name"}:
        changed.update(due=1, next_try_at=0)
    conn.execute(f"UPDATE repositories SET {','.join(f'{name}=?' for name in changed)} WHERE id=?", (*changed.values(), entry.id))
    return True


def note_tips(conn: sqlite3.Connection, repository_id: int, heads: dict[str, str], complete: bool) -> bool:
    known = {row["name"]: row["github_tip"] for row in conn.execute("SELECT name, github_tip FROM branches WHERE repository_id=?", (repository_id,))}
    moved = {name: tip for name, tip in heads.items() if known.get(name) != tip}
    lost = [name for name, tip in known.items() if tip is not None and name not in heads] if complete else []
    for name, tip in moved.items():
        conn.execute("INSERT INTO branches(repository_id, name, github_tip) VALUES(?,?,?) ON CONFLICT(repository_id, name) DO UPDATE SET github_tip=excluded.github_tip", (repository_id, name, tip))
    for name in lost:
        conn.execute("UPDATE branches SET github_tip=NULL WHERE repository_id=? AND name=?", (repository_id, name))
    if lost:
        conn.execute("DELETE FROM branches WHERE repository_id=? AND github_tip IS NULL AND tip IS NULL AND chosen=0", (repository_id,))
    return bool(moved or lost)


def branch_rule(row: sqlite3.Row, chosen: dict[str, Any]) -> str:
    return row["branch_rule"] or chosen["branches"]


def release_rule(row: sqlite3.Row, chosen: dict[str, Any]) -> str:
    return row["release_rule"] or chosen["releases"]


def wanted_branches(conn: sqlite3.Connection, repository_id: int, remote: Remote) -> set[str]:
    row = conn.execute("SELECT * FROM repositories WHERE id=?", (repository_id,)).fetchone()
    rule = branch_rule(row, choices(conn))
    if rule == "all":
        return set(remote.heads)
    if rule == "chosen":
        return {entry["name"] for entry in conn.execute("SELECT name FROM branches WHERE repository_id=? AND chosen=1", (repository_id,))} & set(remote.heads)
    main = remote.default or row["default_branch"]
    return {main} & set(remote.heads)


def set_branch_rule(conn: sqlite3.Connection, repository_id: int, rule: str | None) -> None:
    if rule is not None and rule not in BRANCH_RULES:
        raise ValueError("branches")
    row = conn.execute("SELECT * FROM repositories WHERE id=?", (repository_id,)).fetchone()
    if rule == "chosen" and branch_rule(row, choices(conn)) != "chosen":
        conn.execute("UPDATE branches SET chosen=(tip IS NOT NULL OR name=?) WHERE repository_id=?", (row["default_branch"], repository_id))
    conn.execute("UPDATE repositories SET branch_rule=?, due=1, next_try_at=0 WHERE id=?", (rule, repository_id))


def choose_branch(conn: sqlite3.Connection, repository_id: int, name: str, wanted: bool) -> bool:
    set_branch_rule(conn, repository_id, "chosen")
    return conn.execute("UPDATE branches SET chosen=? WHERE repository_id=? AND name=?", (int(wanted), repository_id, name)).rowcount == 1


def note_refs(conn: sqlite3.Connection, repository_id: int, copy: Copy) -> bool:
    heads, kept, seen = copy.current("heads"), copy.kept(), now_ms()
    known = {row["name"]: row["tip"] for row in conn.execute("SELECT name, tip FROM branches WHERE repository_id=? AND tip IS NOT NULL", (repository_id,))}
    told = {row["ref"] for row in conn.execute("SELECT ref FROM kept_versions WHERE repository_id=?", (repository_id,))}
    fresh = [saved for saved in kept if saved.ref not in told]
    lost = told - {saved.ref for saved in kept}
    moved = {name: tip for name, tip in heads.items() if known.get(name) != tip}
    left = [name for name in known if name not in heads]
    if not (fresh or lost or moved or left):
        return False
    facts = copy.commits(sorted(set(moved.values()) | {saved.commit for saved in fresh if saved.kind != "tags"}))
    before = {row["branch"] for row in conn.execute("SELECT DISTINCT branch FROM snapshots WHERE repository_id=?", (repository_id,))}
    rewritten = {(saved.name, saved.commit) for saved in fresh if saved.kind == "heads" and saved.reason == "replaced"}
    with writing(conn):
        for name, tip in moved.items():
            fact = facts.get(tip) or Commit(tip, 0, "", "")
            reason = "first" if name not in before else "back" if name not in known else "rewritten" if (name, known[name]) in rewritten else "moved"
            conn.execute(
                "INSERT INTO branches(repository_id, name, tip, subject, author, committed_at) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(repository_id, name) DO UPDATE SET tip=excluded.tip, subject=excluded.subject, author=excluded.author, committed_at=excluded.committed_at",
                (repository_id, name, tip, fact.subject, fact.author, fact.at))
            conn.execute(
                "INSERT INTO snapshots(repository_id, branch, commit_id, subject, author, committed_at, seen_at, reason) VALUES(?,?,?,?,?,?,?,?)",
                (repository_id, name, tip, fact.subject, fact.author, fact.at, seen, reason))
        for name in left:
            conn.execute("UPDATE branches SET tip=NULL WHERE repository_id=? AND name=?", (repository_id, name))
        conn.execute("DELETE FROM branches WHERE repository_id=? AND github_tip IS NULL AND tip IS NULL AND chosen=0", (repository_id,))
        for saved in fresh:
            fact = facts.get(saved.commit) or Commit(saved.commit, 0, "", "")
            conn.execute(
                "INSERT INTO kept_versions(repository_id, ref, kind, name, commit_id, subject, author, committed_at, kept_at, reason) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (repository_id, saved.ref, saved.kind, saved.name, saved.commit, fact.subject, fact.author, fact.at, saved.at, saved.reason))
        for ref in lost:
            conn.execute("DELETE FROM kept_versions WHERE repository_id=? AND ref=?", (repository_id, ref))
        if moved or left:
            conn.execute("UPDATE repositories SET changed_at=? WHERE id=?", (seen, repository_id))
    if lost:
        forget_lost_snapshots(conn, repository_id, copy)
    return True


def forget_lost_snapshots(conn: sqlite3.Connection, repository_id: int, copy: Copy) -> None:
    ids = [row["commit_id"] for row in conn.execute("SELECT DISTINCT commit_id FROM snapshots WHERE repository_id=?", (repository_id,))]
    here = copy.present(ids)
    with writing(conn):
        conn.executemany("DELETE FROM snapshots WHERE repository_id=? AND commit_id=?", [(repository_id, commit) for commit in ids if commit not in here])


def index_of(conn: sqlite3.Connection) -> dict[str, Any]:
    entries = [
        {
            "id": row["id"], "name": f"{row['owner']}/{row['name']}", "folder": row["folder"], "code": f"{row['folder']}/code.git",
            "github": f"https://github.com/{row['owner']}/{row['name']}", "default_branch": row["default_branch"], "private": bool(row["private"]),
        }
        for row in conn.execute("SELECT * FROM repositories WHERE copied_at IS NOT NULL ORDER BY lower(name), id")
    ]
    return {"restore": 'git clone "<this folder>/<code>" "<new folder>"   (Git 2.45 or newer)', "repositories": entries}
