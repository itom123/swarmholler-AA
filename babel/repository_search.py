from __future__ import annotations

import contextlib
import re
import sqlite3
import time
import zlib
from pathlib import Path
from typing import Any, Callable, Iterator

from repository_commands import end_tree
from repository_copy import Copy
from repository_text import text_of

DATABASE = "repository-index.sqlite3"
VERSION = 1
MOST_BYTES = 512 * 1024
BATCH = 400
MOST_FOUND = 60
MOST_CANDIDATES = 4000
MOST_LINES = 3
LINE_CHARS = 180
LOOKS = 12
WORD_SECONDS = 0.2
PART_SECONDS = 0.03
FAR_EAST = "\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff"
RUNS = re.compile(f"[{FAR_EAST}]{{2,}}")
SCHEMA = """
CREATE TABLE IF NOT EXISTS texts (
  id    INTEGER PRIMARY KEY,
  blob  TEXT NOT NULL UNIQUE,
  body  BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS paths (
  id    INTEGER PRIMARY KEY,
  path  TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS files (
  repository_id  INTEGER NOT NULL,
  branch         TEXT NOT NULL,
  path_id        INTEGER NOT NULL REFERENCES paths(id),
  blob           TEXT NOT NULL,
  text_id        INTEGER REFERENCES texts(id),
  size           INTEGER NOT NULL,
  PRIMARY KEY (repository_id, branch, path_id)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS files_path ON files(path_id);
CREATE INDEX IF NOT EXISTS files_text ON files(text_id);
CREATE TABLE IF NOT EXISTS tips (
  repository_id  INTEGER NOT NULL,
  branch         TEXT NOT NULL,
  tip            TEXT NOT NULL,
  PRIMARY KEY (repository_id, branch)
) WITHOUT ROWID;
CREATE VIRTUAL TABLE IF NOT EXISTS code USING fts5(body, content='', columnsize=0, detail=none, tokenize='trigram');
CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(body, content='', columnsize=0, detail=none, tokenize="unicode61 remove_diacritics 0 tokenchars '_'");
CREATE VIRTUAL TABLE IF NOT EXISTS names USING fts5(path, content='', columnsize=0, detail=none, tokenize='trigram');
"""


def connect(data: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(Path(data) / DATABASE), timeout=20, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=20000")
    return conn


def create(data: Path) -> None:
    with contextlib.closing(connect(data)) as conn:
        fits = conn.execute("PRAGMA user_version").fetchone()[0] in (0, VERSION)
    if not fits:
        for path in Path(data).glob(f"{DATABASE}*"):
            path.unlink()
    with contextlib.closing(connect(data)) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)
        conn.execute(f"PRAGMA user_version={VERSION}")


def is_made(data: Path) -> bool:
    return (Path(data) / DATABASE).is_file()


def pairs_of(text: str) -> list[str]:
    return sorted({run[at:at + 2] for run in RUNS.findall(text) for at in range(len(run) - 1)})


def words_in(text: str) -> str:
    return " ".join([text, *pairs_of(text)])


@contextlib.contextmanager
def writing(conn: sqlite3.Connection) -> Iterator[None]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.rollback()
        raise
    conn.commit()


def blobs(copy: Copy, wanted: list[str]) -> Iterator[tuple[str, bytes]]:
    child = copy.commands.open_git(copy.place, "cat-file", "--batch")
    try:
        for start in range(0, len(wanted), 50):
            part = wanted[start:start + 50]
            child.stdin.write("".join(f"{name}\n" for name in part).encode())
            child.stdin.flush()
            for name in part:
                facts = child.stdout.readline().split()
                if len(facts) != 3:
                    raise OSError("the reader of a copy ended")
                data = child.stdout.read(int(facts[2]) + 1)
                yield name, data[:-1]
    finally:
        end_tree(child)
        child.stdin.close()
        child.stdout.close()


def listed(copy: Copy, tip: str) -> dict[str, tuple[str, int]]:
    found = {}
    for line in copy.git("ls-tree", "-r", "-l", "-z", "--full-tree", tip).split(b"\0"):
        facts, _, path = line.partition(b"\t")
        parts = facts.split()
        if len(parts) == 4 and parts[1] == b"blob" and parts[3].isdigit():
            found[path.decode("utf-8", "replace")] = (parts[2].decode(), int(parts[3]))
    return found


def add_texts(conn: sqlite3.Connection, copy: Copy, wanted: list[str], beat: Callable[[], None]) -> None:
    fresh: list[tuple[str, str]] = []

    def store() -> None:
        with writing(conn):
            for name, text in fresh:
                made = conn.execute("INSERT OR IGNORE INTO texts(blob, body) VALUES(?,?)", (name, zlib.compress(text.encode("utf-8"), 3)))
                if made.rowcount == 1:
                    conn.execute("INSERT INTO code(rowid, body) VALUES(?,?)", (made.lastrowid, text))
                    conn.execute("INSERT INTO words(rowid, body) VALUES(?,?)", (made.lastrowid, words_in(text)))
        fresh.clear()
        beat()

    for name, data in blobs(copy, wanted):
        if text := text_of(data):
            fresh.append((name, text.replace("\0", " ")))
        if len(fresh) >= BATCH:
            store()
    if fresh:
        store()


def path_ids(conn: sqlite3.Connection, paths: list[str]) -> dict[str, int]:
    ids = {}
    for path in paths:
        row = conn.execute("SELECT id FROM paths WHERE path=?", (path,)).fetchone()
        if row is None:
            number = conn.execute("INSERT INTO paths(path) VALUES(?)", (path,)).lastrowid
            conn.execute("INSERT INTO names(rowid, path) VALUES(?,?)", (number, path))
            ids[path] = number
        else:
            ids[path] = row["id"]
    return ids


def index_branch(conn: sqlite3.Connection, repository_id: int, copy: Copy, branch: str, tip: str, beat: Callable[[], None]) -> None:
    now = listed(copy, tip)
    before = {row["path"]: row["blob"] for row in conn.execute("SELECT p.path, f.blob FROM files f JOIN paths p ON p.id=f.path_id WHERE f.repository_id=? AND f.branch=?", (repository_id, branch))}
    changed = {path: facts for path, facts in now.items() if before.get(path) != facts[0]}
    small = dict.fromkeys(name for name, size in changed.values() if 0 < size <= MOST_BYTES)
    known = {name for name in small if conn.execute("SELECT 1 FROM texts WHERE blob=?", (name,)).fetchone()}
    add_texts(conn, copy, [name for name in small if name not in known], beat)
    with writing(conn):
        for path in before.keys() - now.keys():
            conn.execute("DELETE FROM files WHERE repository_id=? AND branch=? AND path_id=(SELECT id FROM paths WHERE path=?)", (repository_id, branch, path))
        ids = path_ids(conn, list(changed))
        conn.executemany(
            "INSERT OR REPLACE INTO files(repository_id, branch, path_id, blob, text_id, size) VALUES(?,?,?,?,(SELECT id FROM texts WHERE blob=?),?)",
            [(repository_id, branch, ids[path], name, name, size) for path, (name, size) in changed.items()])
        conn.execute("INSERT OR REPLACE INTO tips(repository_id, branch, tip) VALUES(?,?,?)", (repository_id, branch, tip))


def drop_unused(conn: sqlite3.Connection) -> None:
    while rows := conn.execute("SELECT id, body FROM texts t WHERE NOT EXISTS (SELECT 1 FROM files f WHERE f.text_id=t.id) LIMIT ?", (BATCH,)).fetchall():
        with writing(conn):
            for row in rows:
                text = zlib.decompress(row["body"]).decode("utf-8")
                conn.execute("INSERT INTO code(code, rowid, body) VALUES('delete',?,?)", (row["id"], text))
                conn.execute("INSERT INTO words(words, rowid, body) VALUES('delete',?,?)", (row["id"], words_in(text)))
                conn.execute("DELETE FROM texts WHERE id=?", (row["id"],))
    while rows := conn.execute("SELECT id, path FROM paths p WHERE NOT EXISTS (SELECT 1 FROM files f WHERE f.path_id=p.id) LIMIT ?", (BATCH,)).fetchall():
        with writing(conn):
            for row in rows:
                conn.execute("INSERT INTO names(names, rowid, path) VALUES('delete',?,?)", (row["id"], row["path"]))
                conn.execute("DELETE FROM paths WHERE id=?", (row["id"],))


def tips_of(conn: sqlite3.Connection, repository_id: int) -> dict[str, str]:
    return {row["branch"]: row["tip"] for row in conn.execute("SELECT branch, tip FROM tips WHERE repository_id=?", (repository_id,))}


def index(conn: sqlite3.Connection, repository_id: int, copy: Copy | None, heads: dict[str, str], beat: Callable[[], None] = lambda: None) -> bool:
    known = tips_of(conn, repository_id)
    if known == heads:
        return False
    for branch in known.keys() - heads.keys():
        with writing(conn):
            conn.execute("DELETE FROM files WHERE repository_id=? AND branch=?", (repository_id, branch))
            conn.execute("DELETE FROM tips WHERE repository_id=? AND branch=?", (repository_id, branch))
    for branch, tip in heads.items():
        if copy and known.get(branch) != tip:
            index_branch(conn, repository_id, copy, branch, tip, beat)
    drop_unused(conn)
    return True


def words_of(query: str) -> list[str]:
    return list(dict.fromkeys(query.lower().split()))[:8]


def threes(words: list[str]) -> str:
    parts = {word[at:at + 3] for word in words if len(word) >= 3 for at in range(len(word) - 2)}
    return " AND ".join('"%s"' % part.replace('"', '""') for part in sorted(parts))


def whole_words(words: list[str]) -> str:
    parts = []
    for word in words:
        pairs = pairs_of(word)
        plain = [part for part in re.findall(r"\w+", RUNS.sub(" ", word)) if len(part) > 1 or part.isalnum()]
        if not pairs and not plain:
            return ""
        parts += [f'"{pair}"' for pair in pairs]
        parts += [f'"{part}"' + ("*" if index == len(plain) - 1 else "") for index, part in enumerate(plain)]
    return " AND ".join(dict.fromkeys(parts))


def line_marks(text: str, words: list[str]) -> list[dict[str, Any]]:
    low = text.lower()
    if len(low) != len(text):
        low = text
    starts: dict[int, int] = {}
    for word in words:
        at = -1
        for _ in range(LOOKS):
            at = low.find(word, at + 1)
            if at < 0:
                break
            start = low.rfind("\n", 0, at) + 1
            if start not in starts:
                end = low.find("\n", at)
                line = low[start:end if end >= 0 else len(low)]
                starts[start] = sum(other in line for other in words)
            at = max(at, low.find("\n", at) - 1)
    best = sorted(sorted(starts, key=lambda start: (-starts[start], start))[:MOST_LINES])
    ends = [low.find("\n", start) for start in best]
    return [{"line": low.count("\n", 0, start) + 1, "text": around(text[start:end if end >= 0 else len(text)], words)} for start, end in zip(best, ends)]


def around(line: str, words: list[str]) -> str:
    line = line.strip()
    if len(line) <= LINE_CHARS:
        return line
    low = line.lower()
    first = min((at for word in words if (at := low.find(word)) >= 0), default=0)
    start = max(0, min(first - 40, len(line) - LINE_CHARS))
    return ("…" if start else "") + line[start:start + LINE_CHARS] + ("…" if start + LINE_CHARS < len(line) else "")


def name_rank(path: str, words: list[str]) -> tuple[int, int, str]:
    low = path.lower()
    base = low.rsplit("/", 1)[-1]
    stem = base.split(".", 1)[0]
    joined = " ".join(words)
    if joined in (base, stem):
        return 0, len(path), low
    if all(word in base for word in words):
        return (1 if base.startswith(words[0]) else 2), len(path), low
    return 3, len(path), low


def places(conn: sqlite3.Connection, column: str, number: int) -> list[sqlite3.Row]:
    return conn.execute(f"SELECT f.repository_id, f.branch, f.size, f.text_id, p.path FROM files f JOIN paths p ON p.id=f.path_id WHERE f.{column}=?", (number,)).fetchall()


class Finder:
    def __init__(self, conn: sqlite3.Connection, repositories: dict[int, dict[str, Any]], query: str):
        self.conn, self.repositories = conn, repositories
        self.words = words_of(query)
        self.raw = sorted((word.encode("utf-8") for word in self.words), key=len, reverse=True) if all(word == word.upper() or word.isascii() for word in self.words) else []
        self.seen: set[int] = set()
        self.more = False
        self.found: dict[tuple[int, str], dict[str, Any]] = {}

    def best(self, rows: list[sqlite3.Row]) -> dict[tuple[int, str], sqlite3.Row]:
        chosen: dict[tuple[int, str], sqlite3.Row] = {}
        for row in rows:
            repository = self.repositories.get(row["repository_id"])
            if repository is None:
                continue
            key = (row["repository_id"], row["path"])
            if key not in chosen or row["branch"] == repository["main"]:
                chosen[key] = row
        return chosen

    def add(self, row: sqlite3.Row, lines: list[dict[str, Any]]) -> None:
        key = (row["repository_id"], row["path"])
        if key in self.found:
            self.found[key]["lines"] = self.found[key]["lines"] or lines
            return
        main = self.repositories[row["repository_id"]]["main"]
        self.found[key] = {"repository": row["repository_id"], "path": row["path"], "branch": None if row["branch"] == main else row["branch"], "size": row["size"], "lines": lines}

    def names(self) -> None:
        match = threes(self.words)
        if match:
            numbers = [row[0] for row in self.conn.execute("SELECT rowid FROM names WHERE names MATCH ? LIMIT ?", (match, MOST_CANDIDATES))]
            rows = [self.conn.execute("SELECT id, path FROM paths WHERE id=?", (number,)).fetchone() for number in numbers]
        else:
            low = "%" + self.words[0].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            rows = self.conn.execute("SELECT id, path FROM paths WHERE path LIKE ? ESCAPE '\\' LIMIT ?", (low, MOST_CANDIDATES)).fetchall()
        fitting = sorted((row for row in rows if row and all(word in row["path"].lower() for word in self.words)), key=lambda row: name_rank(row["path"], self.words))
        self.more = self.more or len(fitting) > MOST_FOUND // 2
        for row in fitting[:MOST_FOUND // 2]:
            for place in self.best(places(self.conn, "path_id", row["id"])).values():
                self.add(place, [])

    def candidates(self, table: str, match: str, most: int = MOST_CANDIDATES) -> list[int]:
        if not match:
            return []
        return [row[0] for row in self.conn.execute(f"SELECT rowid FROM {table} WHERE {table} MATCH ? ORDER BY rowid DESC LIMIT ?", (match, most))]

    def exact(self, parts: str) -> list[int]:
        whole = whole_words(self.words)
        if not parts or not any(re.search(r"\W", word) for word in self.words):
            return self.candidates("words", whole)
        fitting = set(self.candidates("words", whole, -1))
        return [number for number in self.candidates("code", parts, -1) if number in fitting]

    def fitting(self, data: bytes) -> str | None:
        if self.raw:
            low = data.lower()
            return data.decode("utf-8") if all(word in low for word in self.raw) else None
        text = data.decode("utf-8")
        low = text.lower()
        return text if all(word in low for word in self.words) else None

    def contents(self, numbers: list[int], seconds: float) -> None:
        until = time.monotonic() + seconds
        for number in numbers:
            if number in self.seen:
                continue
            if len(self.found) >= MOST_FOUND or time.monotonic() >= until:
                self.more = True
                return
            self.seen.add(number)
            row = self.conn.execute("SELECT body FROM texts WHERE id=?", (number,)).fetchone()
            text = row and self.fitting(zlib.decompress(row["body"]))
            if not text:
                continue
            lines = line_marks(text, self.words)
            for place in self.best(places(self.conn, "text_id", number)).values():
                self.add(place, lines)

    def run(self) -> list[dict[str, Any]]:
        if not self.words:
            return []
        self.names()
        named = len(self.found)
        parts = threes(self.words)
        self.contents(self.exact(parts), WORD_SECONDS)
        self.contents(self.candidates("code", parts), PART_SECONDS if len(self.found) > named else WORD_SECONDS)
        entries = list(self.found.values())
        return entries[:named] + sorted(entries[named:], key=lambda entry: (-self.repositories[entry["repository"]]["pushed"], entry["path"].lower()))


def search(conn: sqlite3.Connection, repositories: dict[int, dict[str, Any]], query: str) -> tuple[list[dict[str, Any]], bool]:
    finder = Finder(conn, repositories, query)
    found = finder.run()
    tips = {(row["repository_id"], row["branch"]): row["tip"] for row in conn.execute("SELECT * FROM tips")}
    shown = found[:MOST_FOUND]
    for entry in shown:
        entry["tip"] = tips.get((entry["repository"], entry["branch"] or repositories[entry["repository"]]["main"]))
    return shown, finder.more or len(found) > MOST_FOUND
