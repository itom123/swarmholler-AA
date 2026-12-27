from __future__ import annotations

import contextlib
import hashlib
import json
import re
import sqlite3
import urllib.parse
from pathlib import Path
from typing import Any

import repositories as store
import repository_search as finder
from repository_commands import Commands, Trouble, end_tree
from repository_copy import COMMIT, Copy
from repository_reader import Reader, Readers
from repository_text import text_of

SILENT_MS = 120_000
LATE_MS = 30 * 60 * 1000
MOST_TEXT = 2 * 1024 * 1024
PAGE = 40
BLOCK = 256 * 1024
READERS = Readers()
MOST_QUERY = 200


def is_path(path: str) -> bool:
    return len(path) <= 4096 and not re.search(r"[\0\r\n]", path) and all(part not in ("", ".", "..") for part in path.split("/"))


def described(row: sqlite3.Row, chosen: dict[str, Any], counts: dict[int, tuple[int, int]], root: Path, now: int) -> dict[str, Any]:
    here, known = counts.get(row["id"], (0, 0))
    late = row["wanted"] and row["failing_since"] and now - row["failing_since"] >= LATE_MS
    return {
        "id": row["id"], "owner": row["owner"], "name": row["name"], "description": row["description"], "private": bool(row["private"]), "fork": bool(row["fork"]), "archived": bool(row["archived"]),
        "defaultBranch": row["default_branch"], "onGithub": row["on_github"], "wanted": bool(row["wanted"]), "state": row["state"], "share": row["share"], "error": row["error"],
        "late": bool(late), "pushedAt": row["pushed_at"], "copiedAt": row["copied_at"], "changedAt": row["changed_at"], "checkedAt": row["checked_at"], "repairedAt": row["repaired_at"],
        "size": row["size_bytes"], "branchRule": row["branch_rule"], "branchRuleNow": store.branch_rule(row, chosen), "releaseRule": row["release_rule"], "releaseRuleNow": store.release_rule(row, chosen),
        "branches": here, "branchesKnown": known, "issues": row["issues"], "pulls": row["pulls"], "releases": row["releases"], "submodules": row["submodules"], "largeFiles": bool(row["large_files"]),
        "extrasError": row["extras_error"], "removing": bool(row["remove"]), "folder": str(root / row["folder"]), "github": f"https://github.com/{row['owner']}/{row['name']}",
    }


def counts_of(conn: sqlite3.Connection) -> dict[int, tuple[int, int]]:
    return {row["repository_id"]: (row["here"], row["known"]) for row in conn.execute(
        "SELECT repository_id, sum(tip IS NOT NULL) AS here, sum(github_tip IS NOT NULL OR tip IS NOT NULL) AS known FROM branches GROUP BY repository_id")}


def overview(conn: sqlite3.Connection) -> dict[str, Any]:
    chosen, keeper, now = store.choices(conn), conn.execute("SELECT * FROM keeper").fetchone(), store.now_ms()
    counts, root = counts_of(conn), Path(keeper["root"] or ".")
    return {
        "keeper": {"online": now - keeper["seen_at"] < SILENT_MS, "trouble": keeper["trouble"], "troubleSince": keeper["trouble_since"], "free": keeper["free_bytes"], "root": keeper["root"], "comparedAt": keeper["compared_at"]},
        "choices": {"newRepositories": chosen["new_repositories"], "branches": chosen["branches"], "releases": chosen["releases"], "keepDays": chosen["keep_days"]},
        "repositories": [described(row, chosen, counts, root, now) for row in conn.execute("SELECT * FROM repositories ORDER BY on_github='yes' DESC, pushed_at DESC, id")],
    }


def cursor_of(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]


class Desk:
    def __init__(self, handler, main: sqlite3.Connection, user, context):
        self.handler, self.main, self.user, self.context = handler, main, user, context
        self.data = Path(context.DATA_DIR)
        if not store.is_made(self.data):
            store.create(self.data)
        self.conn = store.connect(self.data)

    def refuse(self, status: int, code: str, message: str) -> Exception:
        return self.context.ApiError(status, code, message)

    def nothing(self) -> Exception:
        return self.refuse(404, "not_found", "Nothing here.")

    def row(self, number: int) -> sqlite3.Row:
        row = self.conn.execute("SELECT * FROM repositories WHERE id=?", (number,)).fetchone()
        if row is None:
            raise self.nothing()
        return row

    def note(self, number: int | None, change: dict[str, Any]) -> None:
        self.context.audit(self.main, self.user["id"], "settings.update", "repository", number, change)
        self.main.commit()

    def answer(self, value: dict[str, Any], query: dict[str, str]) -> None:
        cursor = cursor_of(value)
        if query.get("since") == cursor:
            self.handler.send_empty(204)
        else:
            self.handler.send_json(200, {"cursor": cursor, **value})

    def one(self, number: int) -> dict[str, Any]:
        row, keeper = self.row(number), self.conn.execute("SELECT root FROM keeper").fetchone()
        branches = self.conn.execute("SELECT * FROM branches WHERE repository_id=? ORDER BY name<>?, committed_at IS NULL, committed_at DESC, name", (number, row["default_branch"])).fetchall()
        kept = self.conn.execute("SELECT * FROM kept_versions WHERE repository_id=? AND kind='heads' ORDER BY kept_at DESC, ref LIMIT 500", (number,)).fetchall()
        return {
            "repository": described(row, store.choices(self.conn), counts_of(self.conn), Path(keeper["root"] or "."), store.now_ms()),
            "branches": [
                {"name": entry["name"], "tip": entry["tip"], "chosen": bool(entry["chosen"]), "onGithub": entry["github_tip"] is not None, "subject": entry["subject"], "author": entry["author"], "committedAt": entry["committed_at"]}
                for entry in branches],
            "kept": [
                {"branch": entry["name"], "commit": entry["commit_id"], "subject": entry["subject"], "author": entry["author"], "committedAt": entry["committed_at"], "keptAt": entry["kept_at"], "reason": entry["reason"]}
                for entry in kept],
        }

    def choose(self, body: dict[str, Any]) -> None:
        names = {"newRepositories": "new_repositories", "branches": "branches", "releases": "releases", "keepDays": "keep_days"}
        given = {names[name]: value for name, value in body.items() if name in names}
        if not given:
            raise self.refuse(400, "invalid_request", "No choice was given.")
        try:
            with store.writing(self.conn):
                for name, value in given.items():
                    store.choose(self.conn, name, value)
        except (TypeError, ValueError):
            raise self.refuse(400, "invalid_request", "That choice is not possible.") from None
        self.note(None, given)

    def change(self, number: int, body: dict[str, Any]) -> None:
        self.row(number)
        try:
            with store.writing(self.conn):
                self.apply(number, body)
        except ValueError:
            raise self.refuse(400, "invalid_request", "That choice is not possible.") from None
        self.note(number, {name: body[name] for name in ("wanted", "branchRule", "releaseRule") if name in body} or {"branch": True})

    def apply(self, number: int, body: dict[str, Any]) -> None:
        known = {"wanted", "branchRule", "releaseRule", "branch"} & body.keys()
        if not known:
            raise ValueError
        if "wanted" in body:
            if not isinstance(body["wanted"], bool):
                raise ValueError
            self.conn.execute("UPDATE repositories SET wanted=?, due=1, next_try_at=0, attempts=0, extras_try_at=0 WHERE id=? AND remove=0", (int(body["wanted"]), number))
        if "branchRule" in body:
            store.set_branch_rule(self.conn, number, body["branchRule"])
        if "releaseRule" in body:
            if body["releaseRule"] is not None and body["releaseRule"] not in store.RELEASE_RULES:
                raise ValueError
            self.conn.execute("UPDATE repositories SET release_rule=?, extras_try_at=0 WHERE id=?", (body["releaseRule"], number))
        if "branch" in body:
            branch = body["branch"]
            if not isinstance(branch, dict) or not isinstance(branch.get("wanted"), bool) or not store.choose_branch(self.conn, number, str(branch.get("name")), branch["wanted"]):
                raise ValueError

    def place(self, number: int) -> Path:
        return Path(self.conn.execute("SELECT root FROM keeper").fetchone()["root"]) / self.row(number)["folder"] / "code.git"

    def copy(self, number: int) -> Copy:
        row = self.row(number)
        copy = Copy(Commands(self.data / "repositories-work", token=lambda: ""), self.place(number).parent)
        if row["remove"] or not row["copied_at"] or not copy.exists:
            raise self.refuse(409, "not_copied", "There is no copy of this repository yet.")
        return copy

    def commit(self, query: dict[str, str]) -> str:
        commit = query.get("at", "")
        if not COMMIT.fullmatch(commit):
            raise self.nothing()
        return commit

    def path(self, query: dict[str, str]) -> str:
        path = query.get("path", "")
        if path and not is_path(path):
            raise self.nothing()
        return path

    def named(self, reader: Reader, commit: str, path: str) -> tuple[str, str, int]:
        root, facts = reader.facts([f"{commit}^{{commit}}", f"{commit}:{path}"])
        if root is None or facts is None or facts[1] not in ("tree", "blob"):
            raise self.nothing()
        return facts

    def look(self, reader: Reader, commit: str, path: str) -> dict[str, Any]:
        number, kind, size = self.named(reader, commit, path)
        if kind == "tree":
            return {"kind": "folder", "entries": reader.folder(number, len(number) // 2)}
        text = text_of(reader.contents(number)) if size <= MOST_TEXT else None
        return {"kind": "file", "size": size, "text": text, "tooLarge": size > MOST_TEXT}

    def history(self, copy: Copy, commit: str, skip: int) -> dict[str, Any]:
        said = copy.git("log", f"--max-count={PAGE + 1}", f"--skip={skip}", "--encoding=UTF-8", "--format=%H%x1f%ct%x1f%an%x1f%s%x1e", commit).decode("utf-8", "replace")
        parts = [entry.strip("\n").split("\x1f") for entry in said.split("\x1e") if entry.strip("\n")]
        commits = [{"commit": part[0], "committedAt": int(part[1]) * 1000, "author": part[2], "subject": part[3]} for part in parts]
        return {"commits": commits[:PAGE], "more": len(commits) > PAGE}

    def send_head(self, name: str, size: int | None) -> None:
        handler, plain = self.handler, re.sub(r"[^A-Za-z0-9._ -]", "_", name) or "download"
        handler.send_response(200)
        handler.send_header("Content-Type", "application/octet-stream")
        handler.send_header("Content-Disposition", f"attachment; filename=\"{plain}\"; filename*=UTF-8''{urllib.parse.quote(name, safe='')}")
        handler.send_header("X-Content-Type-Options", "nosniff")
        handler.send_header("Content-Security-Policy", "sandbox")
        handler.send_header("Cache-Control", "private, no-store")
        handler.send_header(*(("Transfer-Encoding", "chunked") if size is None else ("Content-Length", str(size))))
        handler.end_headers()

    def stream(self, copy: Copy, name: str, size: int | None, verb: str, *args: str) -> None:
        self.send_head(name, size)
        if self.handler.command == "HEAD":
            return
        out, child = self.handler.wfile, copy.commands.open_git(copy.place, verb, *args)
        child.stdin.close()
        whole = False
        try:
            while block := child.stdout.read(BLOCK):
                out.write(b"%x\r\n%s\r\n" % (len(block), block) if size is None else block)
            whole = child.wait(60) == 0
            if whole and size is None:
                out.write(b"0\r\n\r\n")
        finally:
            end_tree(child)
            child.stdout.close()
            if not whole:
                self.handler.close_connection = True

    def read(self, number: int, what: str, query: dict[str, str]) -> None:
        copy, name = self.copy(number), self.row(number)["name"]
        if what == "bundle":
            self.stream(copy, f"{name}.bundle", None, "bundle", "create", "-", "--all")
            return
        commit, path = self.commit(query), self.path(query)
        with READERS.reading(copy.commands, copy.place) as reader:
            if what == "look":
                said = self.look(reader, commit, path)
            else:
                blob, kind, size = self.named(reader, commit, path if what == "raw" else "")
        if what == "look":
            self.handler.send_json(200, said)
            return
        if what == "history":
            self.handler.send_json(200, self.history(copy, commit, min(int(query["skip"]), 10_000_000) if query.get("skip", "").isdigit() else 0))
        elif what == "archive":
            self.stream(copy, f"{name}-{commit[:7]}.zip", None, "archive", "--format=zip", f"--prefix={name}-{commit[:7]}/", commit)
        elif kind == "blob":
            self.stream(copy, path.rsplit("/", 1)[-1], size, "cat-file", "blob", blob)
        else:
            raise self.nothing()

    def search(self, asked: str) -> dict[str, Any]:
        words = finder.words_of(asked[:MOST_QUERY])
        rows = self.conn.execute("SELECT * FROM repositories WHERE remove=0 ORDER BY pushed_at DESC").fetchall()
        known = {row["id"]: {"name": row["name"], "private": bool(row["private"]), "main": row["default_branch"], "pushed": row["pushed_at"]} for row in rows if row["copied_at"]}
        named = [row["id"] for row in rows if words and row["id"] in known and all(word in f"{row['name']} {row['description']}".lower() for word in words)]
        files, more = [], False
        if words and finder.is_made(self.data):
            with contextlib.closing(finder.connect(self.data)) as index:
                files, more = finder.search(index, known, " ".join(words))
        used = {*named, *(entry["repository"] for entry in files)}
        return {"named": named, "files": files, "more": more, "repositories": {str(number): {"name": known[number]["name"], "private": known[number]["private"]} for number in used}}

    def route(self, method: str, path: str, query: dict[str, str]) -> None:
        if path == "" and method == "GET":
            self.answer(overview(self.conn), query)
            return
        if path == "" and method == "PATCH":
            self.choose(self.handler.read_json())
            self.handler.send_json(200, {"ok": True})
            return
        if path == "/search" and method == "GET":
            self.handler.send_json(200, self.search(query.get("q", "")))
            return
        found = re.fullmatch(r"/(\d{1,15})(?:/(sync|copy|look|raw|archive|bundle|history))?", path)
        if not found:
            raise self.nothing()
        number, what = int(found.group(1)), found.group(2)
        if what is None and method == "GET":
            self.answer(self.one(number), query)
        elif what is None and method == "PATCH":
            self.change(number, self.handler.read_json())
            self.handler.send_json(200, {"ok": True})
        elif what == "sync" and method == "POST":
            self.handler.read_json()
            self.row(number)
            self.conn.execute("UPDATE repositories SET due=1, next_try_at=0, extras_try_at=0 WHERE id=?", (number,))
            self.handler.send_json(202, {"ok": True})
        elif what == "copy" and method == "DELETE":
            self.row(number)
            self.conn.execute("UPDATE repositories SET wanted=0, remove=1, next_try_at=0 WHERE id=?", (number,))
            READERS.close(self.place(number))
            self.note(number, {"copy": "deleted"})
            self.handler.send_json(202, {"ok": True})
        elif what in ("look", "raw", "archive", "bundle", "history") and method == "GET":
            self.read(number, what, query)
        else:
            raise self.nothing()


def handle(handler, conn: sqlite3.Connection, user, method: str, path: str, query: dict[str, str], context) -> None:
    desk = Desk(handler, conn, user, context)
    try:
        desk.route(method, path, query)
    except Trouble as trouble:
        if trouble.code in ("damaged", "failed", "not_found"):
            raise desk.nothing() from None
        raise desk.refuse(503, "unavailable", "The copy cannot be read at the moment.") from None
    finally:
        desk.conn.close()
