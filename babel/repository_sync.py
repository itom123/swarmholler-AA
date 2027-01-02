from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.append(str(Path(__file__).resolve().parent.parent))

import instance_lock  # noqa: E402
import repositories as store  # noqa: E402
import repository_extras as extras  # noqa: E402
import repository_search as search  # noqa: E402
import traffic  # noqa: E402
from repository_commands import EVERYWHERE, Commands, Trouble, hidden  # noqa: E402
from repository_copy import Copy  # noqa: E402

LOOK_SECONDS = 10
COMPARE_SECONDS = 300
PAUSES = (10, 30, 60, 120, 300)
RETRIES = (30, 120, 600, 1800, 3600)
AGAIN_SECONDS = 15
SIGN_SECONDS = 5
TIME_SECONDS = 10
LATE_MS = 24 * 3600 * 1000
FREE_BYTES = 20 * 1024 ** 3
WIKI_MS = 6 * 3600 * 1000
CHECK_MS = 7 * 24 * 3600 * 1000
ALERT_MS = 30 * 60 * 1000
DAY_MS = 24 * 3600 * 1000
COPIES_AT_ONCE = 2
INDEX_FREE_BYTES = 5 * 1024 ** 3
INDEX_AGAIN_SECONDS = 60
PLACE_TROUBLE = ("no_disk", "disk_full", "in_use")
NOTICES = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "SwarmhollerAutoSync" / "notices"
LISTING = "user/repos?affiliation=owner&sort=pushed&direction=desc&per_page=100"
COMPARISON = """query($first: Int!, $after: String) {
  viewer { repositories(first: $first, after: $after, ownerAffiliations: OWNER, orderBy: {field: PUSHED_AT, direction: DESC}) {
    pageInfo { hasNextPage endCursor }
    nodes {
      databaseId name owner { login } description isPrivate isFork isArchived pushedAt diskUsage defaultBranchRef { name }
      refs(refPrefix: "refs/heads/", first: 100) { pageInfo { hasNextPage } nodes { name target { oid } } }
      issues(first: 1, orderBy: {field: UPDATED_AT, direction: DESC}) { nodes { updatedAt } }
      pullRequests(first: 1, orderBy: {field: UPDATED_AT, direction: DESC}) { nodes { updatedAt } }
      releases(first: 1, orderBy: {field: CREATED_AT, direction: DESC}) { totalCount nodes { updatedAt } }
    }
  } }
}"""
REASONS = {
    "signed_out": "GitHub refuses the saved login. Sign in with gh auth login, then run ops\\windows\\start-with-windows.ps1 again.",
    "no_disk": "The backup disk is not there.",
    "disk_full": "The backup disk has less than 20 GB free.",
    "offline": "GitHub does not answer.",
    "rate_limited": "GitHub allows no more requests at the moment.",
}


def epoch_ms(value: str | None) -> int:
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc).timestamp() * 1000) if value else 0


def alert(key: str, text: str) -> None:
    path = NOTICES / (hashlib.sha256(f"repositories {key}".encode()).hexdigest()[:16] + ".json")
    with contextlib.suppress(OSError):
        extras.write_json(path, {"text": text, "createdUTC": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})


def close_to_others(place: Path) -> None:
    if os.name != "nt":
        os.chmod(place, 0o700)
        return
    said = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30, creationflags=hidden(), check=True).stdout
    person = said.strip().rsplit(",", 1)[1].strip('"')
    for rights in (["/reset"], ["/inheritance:r", "/grant:r", f"*{person}:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F"]):
        subprocess.run(["icacls", str(place), *rights], stdin=subprocess.DEVNULL, capture_output=True, timeout=60, creationflags=hidden(), check=True)


class Keeper:
    def __init__(self, data: Path, root: Path, commands: Commands):
        self.data, self.root, self.commands = Path(data), Path(root), commands
        self.halt = threading.Event()
        self.copying: dict[int, Future] = {}
        self.adding: Future | None = None
        self.indexing: Future | None = None
        self.index_at = 0.0
        self.locks: dict[int, threading.Lock] = {}
        self.known_quiet: set[int] = set()
        self.etag = ""
        self.look_at = self.compare_at = 0.0
        self.failures = 0
        self.lock = None
        self.told: set[str] = set()
        self.sign_at = self.time_at = 0.0
        self.is_calm = True
        self.index_lock = threading.Lock()
        self.shares: dict[int, float] = {}
        store.create(self.data)
        search.create(self.data)
        with contextlib.closing(search.connect(self.data)) as index:
            self.indexed: dict[int, int | None] = {row[0]: None for row in index.execute("SELECT DISTINCT repository_id FROM tips")}
        self.conn = store.connect(self.data)
        self.conn.execute("UPDATE repositories SET state=CASE WHEN copied_at IS NULL THEN 'waiting' ELSE 'ready' END, share=0, due=1, busy=0 WHERE state='copying' OR busy=1")
        self.conn.execute("UPDATE keeper SET started_at=?, seen_at=?, root=?", (store.now_ms(), store.now_ms(), str(self.root)))

    def folder(self, row: sqlite3.Row) -> Copy:
        return Copy(self.commands, self.root / row["folder"])

    def lock_of(self, number: int) -> threading.Lock:
        return self.locks.setdefault(number, threading.Lock())

    def set_trouble(self, trouble: Trouble | None) -> None:
        known = self.conn.execute("SELECT trouble, trouble_since FROM keeper").fetchone()
        code = trouble.code if trouble else None
        if known["trouble"] == code:
            return
        since = None if code is None else known["trouble_since"] or store.now_ms()
        self.conn.execute("UPDATE keeper SET trouble=?, trouble_since=?", (code, since))
        print(f"the backup {'waits: ' + code if code else 'goes on'}", flush=True)

    def room(self, more: int = 0) -> None:
        if not self.root.is_dir():
            raise Trouble("no_disk")
        if shutil.disk_usage(self.root).free - more < FREE_BYTES:
            raise Trouble("disk_full")

    def ready_place(self) -> None:
        anchor = Path(self.root.anchor)
        if not anchor.is_dir():
            if self.lock:
                instance_lock.release(self.lock)
                self.lock = None
            raise Trouble("no_disk")
        if not self.root.is_dir():
            self.root.mkdir(parents=True)
            close_to_others(self.root)
            if self.lock:
                instance_lock.release(self.lock)
                self.lock = None
        if self.lock is None:
            try:
                self.lock = instance_lock.acquire(self.root / "keeper.lock")
            except instance_lock.InstanceRunning:
                raise Trouble("in_use") from None
        free = shutil.disk_usage(self.root).free
        known = self.conn.execute("SELECT free_bytes FROM keeper").fetchone()["free_bytes"]
        if known is None or abs(known - free) > 256 * 1024 ** 2:
            self.conn.execute("UPDATE keeper SET free_bytes=?", (free,))
        self.room()

    def look(self) -> None:
        answer = self.commands.read(LISTING, self.etag)
        if answer.status == 200:
            entries = [
                store.Listed(entry["id"], entry["owner"]["login"], entry["name"], entry["description"] or "", entry["private"], entry["fork"], entry["archived"], entry["default_branch"] or "", epoch_ms(entry["pushed_at"]), entry["size"])
                for entry in answer.body or []
            ]
            with store.writing(self.conn):
                for entry in entries:
                    if store.note_listed(self.conn, entry):
                        self.known_quiet.discard(entry.id)
            self.etag = answer.headers.get("etag", "")
        self.conn.execute("UPDATE keeper SET listed_at=?", (store.now_ms(),))

    def compare(self) -> None:
        known = {row["id"] for row in self.conn.execute("SELECT id FROM repositories WHERE on_github='yes'")}
        nodes, after = [], None
        while True:
            page = self.commands.query(COMPARISON, first=min(100, max(20, len(known) + 5)), after=after)["viewer"]["repositories"]
            nodes += [node for node in page["nodes"] if node]
            if not page["pageInfo"]["hasNextPage"]:
                break
            after = page["pageInfo"]["endCursor"]
        if known and not nodes:
            raise Trouble("offline", "GitHub sent an empty list")
        with store.writing(self.conn):
            for node in nodes:
                self.note_compared(node)
        missing = known - {node["databaseId"] for node in nodes}
        for number in missing:
            self.note_missing(number)
        self.conn.execute("UPDATE keeper SET compared_at=?", (store.now_ms(),))

    def note_compared(self, node: dict[str, Any]) -> None:
        number, refs = node["databaseId"], node["refs"] or {"nodes": [], "pageInfo": {"hasNextPage": False}}
        main = (node["defaultBranchRef"] or {}).get("name", "")
        store.note_listed(self.conn, store.Listed(number, node["owner"]["login"], node["name"], node["description"] or "", node["isPrivate"], node["isFork"], node["isArchived"], main or self.main_of(number), epoch_ms(node["pushedAt"]), node["diskUsage"] or 0))
        heads = {ref["name"]: ref["target"]["oid"] for ref in refs["nodes"] if ref["target"]}
        if store.note_tips(self.conn, number, heads, not refs["pageInfo"]["hasNextPage"]):
            self.conn.execute("UPDATE repositories SET due=1, next_try_at=0 WHERE id=?", (number,))
        talk = "/".join((entry["nodes"][0]["updatedAt"] if entry and entry["nodes"] else "") for entry in (node["issues"], node["pullRequests"]))
        released = node["releases"] or {"totalCount": 0, "nodes": []}
        release = f"{released['totalCount']}/{released['nodes'][0]['updatedAt']}" if released["nodes"] else ""
        self.conn.execute("UPDATE repositories SET talk_mark=?, release_mark=? WHERE id=? AND (talk_mark<>? OR release_mark<>?)", (talk, release, number, talk, release))

    def main_of(self, number: int) -> str:
        row = self.conn.execute("SELECT default_branch FROM repositories WHERE id=?", (number,)).fetchone()
        return row["default_branch"] if row else ""

    def note_missing(self, number: int) -> None:
        missed = self.conn.execute("UPDATE repositories SET missed=missed+1 WHERE id=? RETURNING missed", (number,)).fetchone()["missed"]
        if missed < 2:
            return
        try:
            self.commands.read(f"repositories/{number}")
            place = "moved"
        except Trouble as trouble:
            if trouble.code != "not_found":
                raise
            place = "gone"
        self.conn.execute("UPDATE repositories SET on_github=?, due=0, error=NULL, failing_since=NULL, state=CASE WHEN copied_at IS NULL THEN 'waiting' ELSE 'ready' END WHERE id=?", (place, number))
        row = self.conn.execute("SELECT owner, name, copied_at FROM repositories WHERE id=?", (number,)).fetchone()
        print(f"repository {number} is {place}", flush=True)
        if row["copied_at"]:
            alert(f"gone {number}", f"{row['name']} is not in your GitHub account any more\nThe library keeps its copy.")

    def hand_out(self, pool: ThreadPoolExecutor) -> None:
        self.copying = {number: work for number, work in self.copying.items() if not work.done()}
        now = store.now_ms()
        rows = self.conn.execute(
            "SELECT * FROM repositories WHERE remove=1 OR (due=1 AND wanted=1 AND on_github='yes' AND next_try_at<=?) ORDER BY remove DESC, copied_at IS NULL, CASE WHEN copied_at IS NULL THEN github_kb ELSE 0 END, pushed_at DESC", (now,)).fetchall()
        if rows and not traffic.may_run(self.data, traffic.BETTER):
            may_be_late = traffic.may_run(self.data, traffic.ORDERED)
            rows = [row for row in rows if may_be_late and now - (row["pushed_at"] or 0) > LATE_MS]
        first = sum(1 for number in self.copying if self.is_first(number))
        for row in rows:
            if len(self.copying) >= COPIES_AT_ONCE:
                return
            if row["id"] in self.copying:
                continue
            if row["copied_at"] is None and not row["remove"]:
                if first:
                    continue
                first += 1
            self.copying[row["id"]] = pool.submit(self.serve, row["id"])

    def is_first(self, number: int) -> bool:
        row = self.conn.execute("SELECT copied_at FROM repositories WHERE id=?", (number,)).fetchone()
        return bool(row) and row["copied_at"] is None

    def serve(self, number: int) -> None:
        with contextlib.closing(store.connect(self.data)) as conn, self.lock_of(number):
            row = conn.execute("SELECT * FROM repositories WHERE id=?", (number,)).fetchone()
            if row is None:
                return
            if row["remove"]:
                self.remove(conn, row)
                return
            try:
                self.copy(conn, row)
            except Exception as failure:
                self.note_failure(conn, row, failure)
            finally:
                self.shares.pop(number, None)

    def copy(self, conn: sqlite3.Connection, row: sqlite3.Row) -> None:
        number, copy, started = row["id"], self.folder(row), time.monotonic()
        self.room()
        conn.execute("UPDATE repositories SET due=0, busy=1, state=CASE WHEN copied_at IS NULL THEN 'copying' ELSE state END WHERE id=?", (number,))
        copy.prepare(f"{row['owner']}/{row['name']}")
        if not copy.to_rescue():
            store.note_refs(conn, number, copy)
        every = store.branch_rule(row, store.choices(conn)) == "all"
        remote = copy.bring(self.commands.address(row["owner"], row["name"]), lambda remote: store.wanted_branches(conn, number, remote), every, lambda share: self.shares.__setitem__(number, max(share, self.shares.get(number, 0.0))))
        if saved := copy.rescue():
            print(f"repository {number}: {saved} older versions saved from the damaged copy", flush=True)
        copy.tidy()
        with store.writing(conn):
            told = store.note_tips(conn, number, remote.heads, True)
        changed = store.note_refs(conn, number, copy)
        now = store.now_ms()
        facts: dict[str, Any] = {"state": "ready", "share": 0, "busy": 0, "attempts": 0, "next_try_at": 0, "error": None, "failing_since": None, "copied_at": now}
        if row["copied_at"] is None:
            facts["checked_at"] = now
        if changed or row["copied_at"] is None:
            facts["size_bytes"] = copy.size()
            tip = copy.current("heads").get(remote.default)
            if tip:
                facts["submodules"], facts["large_files"] = copy.unusual(tip)
        if remote.default and remote.default != row["default_branch"]:
            facts["default_branch"] = remote.default
        conn.execute(f"UPDATE repositories SET {','.join(f'{name}=?' for name in facts)} WHERE id=?", (*facts.values(), number))
        if changed or row["copied_at"] is None:
            self.write_index(conn)
            print(f"repository {number} copied in {time.monotonic() - started:.1f}s", flush=True)
        if not (told or changed) and number not in self.known_quiet:
            self.known_quiet.add(number)
            conn.execute("UPDATE repositories SET due=1, next_try_at=? WHERE id=? AND due=0", (now + AGAIN_SECONDS * 1000, number))
        elif told or changed:
            self.known_quiet.add(number)

    def note_failure(self, conn: sqlite3.Connection, row: sqlite3.Row, failure: Exception) -> None:
        trouble = failure if isinstance(failure, Trouble) else Trouble("disk_full" if isinstance(failure, OSError) and failure.errno == 28 else "failed", type(failure).__name__)
        if not isinstance(failure, Trouble):
            sys.stderr.write(traceback.format_exc())
        number, now = row["id"], store.now_ms()
        everywhere = trouble.code in EVERYWHERE
        attempts = row["attempts"] if everywhere else row["attempts"] + 1
        wait = PAUSES[2] if everywhere else RETRIES[min(attempts, len(RETRIES)) - 1]
        conn.execute(
            "UPDATE repositories SET due=1, busy=0, share=0, attempts=?, next_try_at=?, error=?, failing_since=COALESCE(failing_since, ?), state=CASE WHEN ? THEN CASE WHEN copied_at IS NULL THEN 'waiting' ELSE 'ready' END ELSE 'failed' END WHERE id=?",
            (attempts, now + wait * 1000, trouble.code, now, everywhere, number))
        print(f"repository {number} was not copied: {trouble.code}", flush=True)
        if trouble.code == "damaged":
            self.repair(conn, row)

    def repair(self, conn: sqlite3.Connection, row: sqlite3.Row) -> None:
        if row["on_github"] != "yes":
            conn.execute("UPDATE repositories SET state='failed', error='damaged', failing_since=COALESCE(failing_since, ?) WHERE id=?", (store.now_ms(), row["id"]))
            return
        try:
            self.folder(row).set_aside()
        except OSError:
            print(f"the damaged copy of repository {row['id']} is in use", flush=True)
            return
        conn.execute("UPDATE repositories SET due=1, next_try_at=0, repaired_at=?, wiki_at=0 WHERE id=?", (store.now_ms(), row["id"]))
        print(f"repository {row['id']} is damaged and is copied again", flush=True)

    def remove(self, conn: sqlite3.Connection, row: sqlite3.Row) -> None:
        try:
            self.folder(row).remove()
        except OSError:
            conn.execute("UPDATE repositories SET next_try_at=? WHERE id=?", (store.now_ms() + 5000, row["id"]))
            time.sleep(1)
            return
        with store.writing(conn):
            if row["on_github"] != "yes":
                conn.execute("DELETE FROM repositories WHERE id=?", (row["id"],))
            else:
                for table in ("snapshots", "kept_versions"):
                    conn.execute(f"DELETE FROM {table} WHERE repository_id=?", (row["id"],))
                conn.execute("UPDATE branches SET tip=NULL WHERE repository_id=?", (row["id"],))
                conn.execute(
                    "UPDATE repositories SET remove=0, state='waiting', copied_at=NULL, changed_at=NULL, checked_at=NULL, repaired_at=NULL, size_bytes=0, share=0, error=NULL, failing_since=NULL, attempts=0, "
                    "next_try_at=0, due=1, busy=0, wiki_at=0, talk_saved='', release_saved='', issues=0, pulls=0, releases=0, extras_error=NULL WHERE id=?", (row["id"],))
        self.write_index(conn)
        print(f"the copy of repository {row['id']} is deleted", flush=True)

    def write_index(self, conn: sqlite3.Connection) -> None:
        with self.index_lock, contextlib.suppress(OSError):
            extras.write_json(self.root / "INDEX.json", store.index_of(conn))

    def hand_out_extras(self, pool: ThreadPoolExecutor) -> None:
        if self.adding and not self.adding.done():
            return
        now, chosen = store.now_ms(), store.choices(self.conn)
        rows = self.conn.execute("SELECT * FROM repositories WHERE copied_at IS NOT NULL AND remove=0 AND extras_try_at<=? ORDER BY extras_try_at, id", (now,)).fetchall()
        for row in rows:
            if works := self.wanted_extras(row, chosen, now):
                self.adding = pool.submit(self.add, row["id"], works)
                return

    def wanted_extras(self, row: sqlite3.Row, chosen: dict[str, Any], now: int) -> list[str]:
        live = row["wanted"] and row["on_github"] == "yes"
        works = []
        if live and row["talk_mark"] not in ("/", "", row["talk_saved"]):
            works.append("talk")
        if live and row["wiki_at"] < now - WIKI_MS:
            works.append("wiki")
        if live and row["release_mark"] and f"{store.release_rule(row, chosen)} {row['release_mark']}" != row["release_saved"]:
            works.append("releases")
        if (row["checked_at"] or 0) < now - CHECK_MS:
            works.append("check")
        if chosen["keep_days"] and self.conn.execute("SELECT 1 FROM kept_versions WHERE repository_id=? AND kept_at<?", (row["id"], now - chosen["keep_days"] * DAY_MS)).fetchone():
            works.append("forget")
        return works

    def add(self, number: int, works: list[str]) -> None:
        with contextlib.closing(store.connect(self.data)) as conn:
            for work in works:
                row = conn.execute("SELECT * FROM repositories WHERE id=? AND remove=0", (number,)).fetchone()
                if row is None:
                    return
                now = store.now_ms()
                try:
                    getattr(self, f"add_{work}")(conn, row)
                    conn.execute("UPDATE repositories SET extras_error=NULL, extras_attempts=0, size_bytes=? WHERE id=?", (self.folder(row).size(), number))
                except extras.Later:
                    conn.execute("UPDATE repositories SET extras_try_at=? WHERE id=?", (now + RETRIES[3] * 1000, number))
                    return
                except Exception as failure:
                    code = failure.code if isinstance(failure, Trouble) else "failed"
                    if not isinstance(failure, Trouble):
                        sys.stderr.write(traceback.format_exc())
                    attempts = row["extras_attempts"] + 1
                    conn.execute("UPDATE repositories SET extras_error=?, extras_attempts=?, extras_try_at=? WHERE id=?", (f"{work}:{code}", attempts, now + RETRIES[min(attempts, len(RETRIES)) - 1] * 1000, number))
                    print(f"repository {number}: {work} failed with {code}", flush=True)
                    if code == "damaged":
                        with self.lock_of(number):
                            self.repair(conn, row)
                    return

    def add_talk(self, conn: sqlite3.Connection, row: sqlite3.Row) -> None:
        since = max(row["talk_saved"].split("/")) if row["talk_saved"] else ""
        issues, pulls = extras.save_talk(self.commands, f"repos/{row['owner']}/{row['name']}", self.root / row["folder"], since)
        conn.execute("UPDATE repositories SET talk_saved=?, issues=?, pulls=? WHERE id=?", (row["talk_mark"], issues, pulls, row["id"]))

    def add_wiki(self, conn: sqlite3.Connection, row: sqlite3.Row) -> None:
        with self.lock_of(row["id"]):
            copy = self.folder(row)
            copy.bring_wiki(self.commands.address(row["owner"], row["name"] + ".wiki"))
            store.note_refs(conn, row["id"], copy)
        conn.execute("UPDATE repositories SET wiki_at=? WHERE id=?", (store.now_ms(), row["id"]))

    def add_releases(self, conn: sqlite3.Connection, row: sqlite3.Row) -> None:
        rule = store.release_rule(row, store.choices(conn))
        count = extras.save_releases(self.commands, f"repos/{row['owner']}/{row['name']}", self.root / row["folder"], rule, self.room, lambda: None)
        conn.execute("UPDATE repositories SET release_saved=?, releases=? WHERE id=?", (f"{rule} {row['release_mark']}", count, row["id"]))

    def add_check(self, conn: sqlite3.Connection, row: sqlite3.Row) -> None:
        self.folder(row).check()
        conn.execute("UPDATE repositories SET checked_at=? WHERE id=?", (store.now_ms(), row["id"]))

    def add_forget(self, conn: sqlite3.Connection, row: sqlite3.Row) -> None:
        days = store.choices(conn)["keep_days"]
        if not days:
            return
        with self.lock_of(row["id"]):
            copy = self.folder(row)
            copy.drop_kept(store.now_ms() - days * DAY_MS)
            store.note_refs(conn, row["id"], copy)

    def hand_out_index(self, pool: ThreadPoolExecutor, now: float) -> None:
        if (self.indexing and not self.indexing.done()) or now < self.index_at:
            return
        rows = self.conn.execute("SELECT id, changed_at FROM repositories WHERE copied_at IS NOT NULL AND remove=0 ORDER BY pushed_at DESC").fetchall()
        changed = {row["id"]: row["changed_at"] or 0 for row in rows}
        number = next((number for number in [*(self.indexed.keys() - changed.keys()), *changed] if number not in changed or self.indexed.get(number) != changed[number]), None)
        if number is not None:
            self.indexing = pool.submit(self.index, number, changed.get(number))

    def index(self, number: int, changed: int | None) -> None:
        try:
            if shutil.disk_usage(self.data).free < INDEX_FREE_BYTES:
                raise Trouble("disk_full")
            with contextlib.closing(store.connect(self.data)) as conn, contextlib.closing(search.connect(self.data)) as index:
                row = conn.execute("SELECT * FROM repositories WHERE id=?", (number,)).fetchone()
                copy = self.folder(row) if row and changed is not None else None
                started = time.monotonic()
                if search.index(index, number, copy, copy.current("heads") if copy else {}):
                    print(f"repository {number} can be searched after {time.monotonic() - started:.1f}s", flush=True)
            if changed is None:
                self.indexed.pop(number, None)
            else:
                self.indexed[number] = changed
        except Exception as failure:
            self.index_at = time.monotonic() + INDEX_AGAIN_SECONDS
            print(f"repository {number} could not be indexed: {failure.code if isinstance(failure, Trouble) else type(failure).__name__}", flush=True)

    def tell_owner(self) -> None:
        now, late = store.now_ms(), set()
        keeper = self.conn.execute("SELECT * FROM keeper").fetchone()
        if keeper["trouble"] and now - keeper["trouble_since"] >= ALERT_MS:
            late.add("all")
            if "all" not in self.told:
                alert("all", "The backup of your GitHub repositories waits\n" + REASONS.get(keeper["trouble"], "It tries again by itself."))
        for row in self.conn.execute("SELECT id, name FROM repositories WHERE state='failed' AND wanted=1 AND failing_since<=?", (now - ALERT_MS,)):
            key = str(row["id"])
            late.add(key)
            if key not in self.told:
                alert(key, f"{row['name']} is not backed up at the moment\nThe last good copy is safe. The library tries again by itself.")
        self.told = late

    def trouble(self) -> str | None:
        return self.conn.execute("SELECT trouble FROM keeper").fetchone()["trouble"]

    def trouble_of(self, failure: Exception, otherwise: str) -> Trouble:
        if isinstance(failure, sqlite3.Error):
            raise failure
        if isinstance(failure, Trouble):
            return failure
        if otherwise == "failed":
            sys.stderr.write(traceback.format_exc())
        return Trouble(otherwise, type(failure).__name__)

    def has_place(self, now: float) -> bool:
        try:
            self.ready_place()
        except Exception as failure:
            self.set_trouble(self.trouble_of(failure, "no_disk"))
            return False
        if self.trouble() in PLACE_TROUBLE:
            self.set_trouble(None)
            self.look_at = now
        return True

    def ask_github(self, now: float) -> None:
        if now < min(self.look_at, self.compare_at):
            return
        try:
            if now >= self.look_at:
                self.look()
                self.look_at = now + LOOK_SECONDS
            if now >= self.compare_at:
                self.compare()
                self.compare_at = now + COMPARE_SECONDS
        except Exception as failure:
            self.set_trouble(self.trouble_of(failure, "failed"))
            self.look_at = now + PAUSES[min(self.failures, len(PAUSES) - 1)]
            self.compare_at = max(self.compare_at, self.look_at)
            self.failures += 1
        else:
            self.failures = 0
            self.set_trouble(None)

    def has_time(self, now: float) -> bool:
        if now >= self.time_at:
            self.time_at, self.is_calm = now + TIME_SECONDS, traffic.may_run(self.data, traffic.BETTER)
        return self.is_calm

    def turn(self, pool: ThreadPoolExecutor, side: ThreadPoolExecutor, reading: ThreadPoolExecutor | None = None) -> None:
        now = time.monotonic()
        if now >= self.sign_at:
            self.sign_at = now + SIGN_SECONDS
            self.conn.execute("UPDATE keeper SET seen_at=?", (store.now_ms(),))
        if self.has_place(now):
            self.ask_github(now)
        for number, share in list(self.shares.items()):
            self.conn.execute("UPDATE repositories SET share=?, state='copying' WHERE id=? AND busy=1 AND share<>?", (round(share, 2), number, round(share, 2)))
        if not self.trouble():
            self.hand_out(pool)
            if self.has_time(now):
                self.hand_out_extras(side)
        if reading and self.trouble() not in PLACE_TROUBLE and self.has_time(now):
            self.hand_out_index(reading, now)
        self.tell_owner()

    def run(self, pause: float = 1.0) -> None:
        with ThreadPoolExecutor(COPIES_AT_ONCE, "copy") as pool, ThreadPoolExecutor(1, "extras") as side, ThreadPoolExecutor(1, "index") as reading:
            while not self.halt.is_set():
                try:
                    self.turn(pool, side, reading)
                except sqlite3.Error:
                    sys.stderr.write(traceback.format_exc())
                self.halt.wait(pause)

    def close(self) -> None:
        self.halt.set()
        self.conn.close()
        if self.lock:
            instance_lock.release(self.lock)
            self.lock = None


def main() -> None:
    from logsetup import setup as setup_logs

    setup_logs("repositories")
    data = Path(sys.argv[1])
    lock = instance_lock.acquire(data / "repositories.service.lock")
    keeper = Keeper(data, store.root_of(data), Commands(data / "repositories-work"))
    print("the backup of the GitHub repositories starts", flush=True)
    try:
        keeper.run()
    finally:
        keeper.close()
        instance_lock.release(lock)


if __name__ == "__main__":
    main()
