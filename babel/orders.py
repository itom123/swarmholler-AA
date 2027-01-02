from __future__ import annotations

import contextlib
import json
import logging
import shutil
import sqlite3
import threading
import time
import urllib.parse
import uuid
from collections import defaultdict
from collections.abc import Callable, Iterable
from typing import Any

import arrivals
import catalogues
import deep_index
import desk_answers
import doors
import traffic
import vault
from book_names import companion_of, said_once, tongue_of, volume_of

LOG = logging.getLogger("orders")

A_DAY, AT_ONCE, FEW = 20, 10, 3
MOST_COPIES = 3
SILENT_SECONDS, LAST_SECONDS, LOOK_SECONDS, IDLE_SECONDS = 60.0, 180.0, 2.0, 30.0
SLOWEST_LOAD = 256 * 1024
LEAST_LOAD, MANY_SEEDS, UNPROVEN = 32 * 1024 ** 2, 10, 1.5
SLOW_AFTER, SLOW_LEFT, STILL_SECONDS, LONGEST_PAUSE, LONGEST_BUSY = 90.0, 600, 90.0, 60.0, 600.0
AGAIN_SECONDS, LATER_SECONDS, PATIENCE_SECONDS = 600.0, 6 * 3600.0, 12 * 3600.0
MOST_RETRIES, LATE_SECONDS, LONGEST_SECONDS = 3, 1800.0, 3 * 86400.0
KEEP_LEFT = 3
TRANSFERS = 3
LEAST_FREE = 50 * 1024 ** 3
LARGEST_PACKAGE = 1024 ** 3
NEWS_HOURS = 72
COPIES, SOURCE_Z, TORRENT, PACKAGE, PAPER = "copies", "source z", catalogues.TORRENT, catalogues.PACKAGE, "paper"
FORMS = {"pdf": 0, "epub": 1, "mobi": 2, "azw3": 2, "djvu": 3}

NOT_KNOWN = "This work is not known any more. Search for it again and use the new id."
NO_ROOM = "The library has no room for new books now."
ENOUGH = f"The limit is {A_DAY} books a day. It starts again at midnight."
REASONS = {
    "no_space": "The vault of the member is full.", "too_large": "The file is too large for the vault.", "no_downloads_left": "The downloads of today are used up.", "cancelled": "The member cancelled it.",
    "not_found": "No source has it now.", "silent": "No source sent it.", "unreadable": "The files that came were damaged.", "unavailable": "The sources did not answer.", "off": "The source is switched off.", "interrupted": "The download broke off.",
    "poor": "No source has a good copy now."}


def is_proven(edition: dict[str, Any]) -> bool:
    return edition["state"] == catalogues.READY


def cost_of(way: dict[str, Any]) -> float:
    if way["by"] not in (TORRENT, PACKAGE):
        return 0.0
    edition = way["edition"]
    return max(edition.get("load") or 0, edition.get("size") or 0, LEAST_LOAD) * (1.0 if is_proven(edition) else UNPROVEN) / min(max(edition.get("seeds") or 0, 1), MANY_SEEDS)


def quickest(ways: list[dict[str, Any]]) -> list[dict[str, Any]]:
    tongues = set(str(ways[0]["edition"].get("language") or "").split(",")) - {""} if ways else set()

    def place(way: dict[str, Any]) -> tuple:
        edition = way["edition"]
        own = set(str(edition.get("language") or "").split(",")) - {""}
        return bool(tongues and own and not tongues & own), FORMS.get(str(edition.get("format") or ""), 0) > 1, not edition.get("year"), cost_of(way)

    return sorted(ways, key=place)


def ways_of(work: dict[str, Any], is_waited_for: bool) -> list[dict[str, Any]]:
    kinds: dict[str, list[dict[str, Any]]] = {COPIES: [], TORRENT: [], "few": [], PACKAGE: []}
    for edition in work["editions"]:
        mode = (edition.get("way") or {}).get("mode")
        if not mode or edition["state"] == catalogues.NOT_AVAILABLE or companion_of(edition.get("title") or "") != companion_of(work.get("title") or ""):
            continue
        if mode != "file":
            kinds[COPIES if edition["state"] == catalogues.READY else "few"].append({"by": PAPER if mode == "open" else COPIES, "edition": edition})
        elif edition["reason"] == "package":
            if (edition.get("package") or 0) <= LARGEST_PACKAGE:
                kinds[PACKAGE].append({"by": PACKAGE, "edition": edition})
        else:
            kinds[TORRENT if is_proven(edition) or edition["reason"] == "not_checked" else "few"].append({"by": TORRENT, "edition": edition})
    torrents = quickest(kinds[TORRENT])
    live = [{"by": SOURCE_Z}] if work.get("at_source_z") or is_waited_for and work.get("kind") != "article" or not kinds[COPIES] and not torrents else []
    near = [*live, *torrents] if is_waited_for else [*torrents, *live]
    found, copies = [], 0
    for way in (*kinds[COPIES], *near, *kinds["few"], *kinds[PACKAGE]):
        copies += way["by"] != SOURCE_Z
        if way["by"] == SOURCE_Z or copies <= MOST_COPIES:
            found.append(way)
    return found


def has_few_seeds(row: sqlite3.Row) -> bool:
    ways = json.loads(row["ways"])
    edition = ways[0].get("edition", {}) if ways else {}
    return not row["arrival_id"] and edition.get("state") == catalogues.UNCERTAIN and edition.get("reason") != "not_checked"


def next_cost(row: sqlite3.Row) -> float:
    ways = json.loads(row["ways"])
    return cost_of(ways[0]) if ways and not row["arrival_id"] else 0.0


def place_of(way: dict[str, Any]) -> str:
    return way["edition"].get("place") or way["by"] if way["by"] in (TORRENT, PACKAGE) else way["by"]


def title_of(work: dict[str, Any]) -> str:
    return catalogues.told(work, None)["title"]


def details_of(work: dict[str, Any], edition: dict[str, Any]) -> dict[str, Any]:
    languages = [tongue for tongue in str(edition.get("language") or work.get("language") or "").split(",") if tongue]
    return {
        "title": title_of(work), "authors": [name for name in catalogues.NAMES.split(said_once(work["author"])) if name], "year": edition.get("year") or work.get("year"), "language": languages[0] if len(languages) == 1 else None,
        "isbn": " ".join(edition.get("isbns") or []), "doi": edition.get("doi"), "size": edition.get("size"), "kind": "journal" if work["kind"] == "article" else "book", "journal": work.get("journal")}


def ordered_today(conn: sqlite3.Connection, user_id: int) -> int:
    return conn.execute("SELECT count(*) FROM orders WHERE user_id=? AND created_at>=?", (user_id, deep_index.stamp(deep_index.day()[0]))).fetchone()[0]


def has_room(api, conn: sqlite3.Connection) -> bool:
    return shutil.disk_usage(api.DATA_DIR).free >= LEAST_FREE


def order_named(conn: sqlite3.Connection, user_id: int, name: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM orders WHERE user_id=? AND work_id=?", (user_id, name)).fetchone()


def add(api, conn: sqlite3.Connection, user, names: list[str], question: str = "", agent_id: str | None = None) -> list[dict[str, Any]]:
    holdings, answers = catalogues.Holdings(conn, user), []
    for name in dict.fromkeys(names):
        work = catalogues.work_named(conn, user["id"], name) or desk_answers.work_named(conn, user["id"], name)
        known = order_named(conn, user["id"], name)
        said = {"work": name, **({"title": title_of(work)} if work else {})}
        if known and known["state"] == "coming":
            answers.append({**said, "state": catalogues.ON_THE_WAY})
        elif not work:
            answers.append({**said, "state": "refused", "reason": NOT_KNOWN})
        elif book := (known["item_id"] if known and known["item_id"] in holdings.books else holdings.book(work)):
            answers.append({**said, "state": catalogues.HERE, "book": book})
        elif not has_room(api, conn):
            answers.append({**said, "state": "refused", "reason": NO_ROOM})
        elif ordered_today(conn, user["id"]) >= A_DAY:
            answers.append({**said, "state": "refused", "reason": ENOUGH})
        else:
            ways = ways_of(catalogues.learned(work, catalogues.lessons(conn)), len(names) <= FEW)
            if not ways:
                answers.append({**said, "state": "refused", "reason": catalogues.NOBODY})
                continue
            begin(api, conn, user["id"], name, work, ways, question, agent_id)
            answers.append({**said, "state": catalogues.ON_THE_WAY})
    return answers


def begin(api, conn: sqlite3.Connection, user_id: int, name: str, work: dict[str, Any], ways: list[dict[str, Any]], question: str, agent_id: str | None) -> None:
    now = catalogues.stamp()
    with vault.writing(conn):
        conn.execute("DELETE FROM orders WHERE user_id=? AND work_id=? AND state<>'coming'", (user_id, name))
        made = conn.execute(
            "INSERT OR IGNORE INTO orders(id,user_id,agent_id,work_id,work,ways,question,state,created_at,changed_at) VALUES(?,?,?,?,?,?,?,'coming',?,?)",
            (str(uuid.uuid4()), user_id, agent_id, name, json.dumps(work, ensure_ascii=False), json.dumps(ways, ensure_ascii=False), question, now, now)).rowcount
        if made:
            api.audit(conn, user_id, "order.added", "work", name, {"title": work["title"], "agent": agent_id})


def cancel(api, conn: sqlite3.Connection, user_id: int, name: str, stop: Callable[[int, str], None]) -> bool:
    row = order_named(conn, user_id, name)
    if not row or row["state"] != "coming":
        return False
    with vault.writing(conn):
        conn.execute("UPDATE orders SET state='failed', reason='cancelled', arrival_id=NULL, changed_at=? WHERE id=?", (catalogues.stamp(), row["id"]))
        api.audit(conn, user_id, "order.cancelled", "work", name, {})
    if row["arrival_id"] and (job := arrivals.drop(api, conn, user_id, row["arrival_id"])):
        stop(user_id, job)
    return True


def readable(data, sums: Iterable[str]) -> set[str]:
    import book_pages

    if not book_pages.is_made(data):
        return set()
    with contextlib.closing(book_pages.connect(data, True)) as index:
        return {row[0] for row in index.execute("SELECT sha256 FROM books WHERE state='read' AND sha256 IN (SELECT value FROM json_each(?))", (json.dumps(sorted(sums)),))}


WAITS_FOR_A_TRANSFER = "SELECT 1 FROM orders WHERE state='coming' AND arrival_id IS NULL AND COALESCE(not_before,0)<=? AND json_extract(ways,'$[0].by') IN (?,?)"
LISTED = (
    "SELECT o.*, a.state AS arrival, a.job_id, i.deleted_at, f.sha256 FROM orders o LEFT JOIN arrivals a ON a.id=o.arrival_id LEFT JOIN items i ON i.id=o.item_id LEFT JOIN item_files f ON f.item_id=i.id "
    "WHERE o.user_id=? AND (o.state='coming' OR o.changed_at>=?) ORDER BY o.created_at DESC, o.id")


def listed(conn: sqlite3.Connection, user_id: int, progress_of: Callable[[str], tuple[float | None, int | None]], hours: float = NEWS_HOURS) -> dict[str, dict[str, Any]]:
    found = {}
    for row in conn.execute(LISTED, (user_id, catalogues.stamp(time.time() - 3600 * hours))):
        share, left = progress_of(row["arrival_id"]) if row["arrival_id"] and row["state"] == "coming" else (None, None)
        state = "waits" if row["state"] == "coming" and not share and not row["job_id"] else "gone" if row["state"] == "ready" and (row["deleted_at"] or not row["item_id"]) else row["state"]
        found[row["work_id"]] = {
            "state": state, "work": json.loads(row["work"]), "item": row["item_id"] if state == "ready" else None, "sha256": row["sha256"], "changed_at": row["changed_at"], "created_at": row["created_at"],
            **({"share": share} if share is not None else {}), **({"left": left} if left is not None else {}), **({"is_late": True} if state == "waits" and (row["not_before"] or 0) > time.time() + LATE_SECONDS else {}), **({"reason": REASONS.get(row["reason"], REASONS["unavailable"]), "why": row["reason"]} if state == "failed" else {})}
    return found


def best_live(rows: list[dict[str, Any]], work: dict[str, Any], most: int) -> dict[str, Any] | None:
    wanted = doors.Work((work["title"],), tuple(filter(None, catalogues.NAMES.split(work["author"]))), "", "")
    names = doors.names_of_title(work["title"])
    tongues = {tongue for tongue in str(work.get("language") or "").split(",") if tongue}
    fitting = []
    for place, row in enumerate(rows):
        form, size, tongue = str(row.get("extension") or row.get("format") or "").lower(), int(row.get("filesize") or row.get("size_bytes") or row.get("size") or 0), tongue_of(row.get("language"))
        title = str(row.get("title") or "")
        authors = [str(name) for name in row.get("authors") or ()]
        is_it = doors.is_titled(doors.names_of_title(title), names) and doors.is_by(wanted, authors) and volume_of(title) == volume_of(work["title"]) and companion_of(title) == companion_of(work["title"])
        if form in FORMS and size <= most and is_it and (not tongue or not tongues or tongue in tongues):
            fitting.append((size > doors.HEAVY, not row.get("year") or not row.get("publisher"), FORMS[form], place, {**row, "size": size, "form": form}))
    return min(fitting, key=lambda one: one[:4])[4] if fitting else None


class Follower:
    def __init__(self, api, follower: arrivals.Follower, clock: Callable[[], float] = time.time):
        self.api, self.arrivals, self.clock = api, follower, clock
        self.service = arrivals.JobService(api)
        self._bell = threading.Event()
        self._heard: dict[str, tuple[int, float]] = {}
        self._is_stopped = False
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._work, name="orders", daemon=True)
        self._thread.start()

    def stop(self, seconds: float = 5.0) -> None:
        self._is_stopped = True
        self._bell.set()
        if self._thread:
            self._thread.join(seconds)

    def wake(self) -> None:
        self._bell.set()

    def _work(self) -> None:
        while not self._is_stopped:
            pause = IDLE_SECONDS
            try:
                with contextlib.closing(self.api.db()) as conn:
                    pause = self.round(conn)
            except Exception:
                LOG.warning("The orders could not be followed", exc_info=True)
            self._bell.wait(pause)
            self._bell.clear()

    def round(self, conn: sqlite3.Connection) -> float:
        rows = conn.execute("SELECT o.* FROM orders o JOIN users u ON u.id=o.user_id WHERE o.state='coming' AND u.status='active' ORDER BY o.created_at, o.id").fetchall()
        turns: dict[int, int] = defaultdict(int)
        placed = []
        for row in sorted(rows, key=lambda row: (has_few_seeds(row), next_cost(row), row["created_at"], row["id"])):
            placed.append((has_few_seeds(row), turns[row["user_id"]], next_cost(row), row["created_at"], row["id"]))
            turns[row["user_id"]] += 1
        for *_, name in sorted(placed):
            if self._is_stopped:
                break
            row = conn.execute("SELECT * FROM orders WHERE id=? AND state='coming'", (name,)).fetchone()
            try:
                if row and (row["not_before"] or 0) <= self.clock():
                    self.step(conn, row)
            except arrivals.Away:
                continue
            except Exception:
                LOG.warning("An order could not be followed", exc_info=True)
                conn.rollback()
                self.change(conn, row, not_before=self.clock() + AGAIN_SECONDS)
        return LOOK_SECONDS if rows else IDLE_SECONDS

    def change(self, conn: sqlite3.Connection, row: sqlite3.Row, **values: Any) -> bool:
        names = ", ".join(f"{name}=?" for name in values)
        with vault.writing(conn):
            return conn.execute(f"UPDATE orders SET {names} WHERE id=? AND state='coming'", (*values.values(), row["id"])).rowcount == 1

    def step(self, conn: sqlite3.Connection, row: sqlite3.Row) -> None:
        user = conn.execute("SELECT * FROM users WHERE id=?", (row["user_id"],)).fetchone()
        if row["arrival_id"]:
            self.look(conn, user, row)
        else:
            self.next_way(conn, user, row)

    def look(self, conn: sqlite3.Connection, user, row: sqlite3.Row) -> None:
        arrival = conn.execute("SELECT * FROM arrivals WHERE id=? AND user_id=?", (row["arrival_id"], user["id"])).fetchone()
        if arrival is None or arrival["state"] == "offered":
            self.end(conn, row, "failed", "cancelled")
        elif arrival["state"] == "ready":
            self.note(conn, row, "arrived")
            self.end(conn, row, "ready", None, arrival["item_id"])
        elif arrival["state"] == "failed":
            conn.execute("DELETE FROM arrivals WHERE id=? AND state='failed'", (arrival["id"],))
            conn.commit()
            is_poor = json.loads(arrival["details"]).get(arrivals.HOME_MADE)
            self.failed(conn, row, "poor" if is_poor else arrival["error"] or "unavailable", arrival["job_id"])
        elif arrival["job_id"] and (trouble := self.trouble(conn, user, row, arrival["job_id"])):
            if job := arrivals.drop(self.api, conn, user["id"], arrival["id"]):
                self.arrivals.cancel(user["id"], job)
            self.failed(conn, row, trouble)

    def trouble(self, conn: sqlite3.Connection, user, row: sqlite3.Row, job_id: str) -> str | None:
        way, ways = json.loads(row["way"]), json.loads(row["ways"])
        is_last = not ways
        if way["by"] not in (TORRENT, PACKAGE):
            return None
        patience = max(LAST_SECONDS if is_last else 0, SILENT_SECONDS + (way["edition"].get("load") or 0) / SLOWEST_LOAD)
        if is_last and not conn.execute(WAITS_FOR_A_TRANSFER, (self.clock(), TORRENT, PACKAGE)).fetchone():
            return None
        _, answer = self.service.call(self.api.legacy_client_id(user), "GET", f"/api/jobs/{job_id}")
        job = answer.get("job") or {}
        began, came = float(job.get("started_at") or 0), int(job.get("bytes_downloaded") or 0)
        if job.get("status") not in ("resolving", "downloading") or not began:
            return None
        if not came:
            return "silent" if self.clock() - began > patience else None
        if self._heard.get(row["id"], (0, 0.0))[0] != came:
            self._heard[row["id"]] = came, self.clock()
        if ways and self.clock() - self._heard[row["id"]][1] > STILL_SECONDS:
            return "silent" if way.get("again") else "slow"
        has_other = any(other["by"] == TORRENT for other in ways)
        return "slow" if has_other and not way.get("again") and self.clock() - began > SLOW_AFTER and (job.get("eta_seconds") or 0) > SLOW_LEFT else None

    def second_turn(self, row: sqlite3.Row, later: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], float | None]:
        if not later or row["created_at"] <= catalogues.stamp(self.clock() - LONGEST_SECONDS):
            return [], later, None
        ways = sorted(later, key=lambda way: (not way.get("is_slow"), not way.get("is_poor")))
        return ways, [], None if ways[0].get("is_slow") or ways[0].get("is_poor") else self.clock() + LATER_SECONDS

    def failed(self, conn: sqlite3.Connection, row: sqlite3.Row, error: str, job_id: str | None = None) -> None:
        way, ways = json.loads(row["way"]), json.loads(row["ways"])
        self.note(conn, row, error)
        if error == "no_space":
            return self.end(conn, row, "failed", error)
        later = json.loads(row["later"])
        values: dict[str, Any] = {"arrival_id": None, "way": None, "reason": error}
        if error == "no_downloads_left":
            later.append(way)
        elif error in ("unavailable", "interrupted") and way.get("tries", 0) + 1 < MOST_RETRIES:
            ways.append({**way, "tries": way.get("tries", 0) + 1})
            values["not_before"] = None if len(ways) > 1 else self.clock() + AGAIN_SECONDS
        elif error in ("silent", "not_found") and way["by"] == TORRENT and not way.get("again"):
            later.append({**way, "again": True})
        elif error == "slow":
            later.append({**way, "again": True, "is_slow": True})
        elif error == "poor":
            later.append({**way, "again": True, "is_poor": True, "job": job_id})
            if way["by"] == SOURCE_Z and not way.get("without"):
                ways.insert(0, {"by": SOURCE_Z, "without": way["edition"]["way"]["id"]})
        if not ways:
            ways, later, values["not_before"] = self.second_turn(row, later)
        self.change(conn, row, **values, ways=json.dumps(ways, ensure_ascii=False), later=json.dumps(later, ensure_ascii=False))
        if not ways:
            self.end(conn, row, "failed", error)

    def next_way(self, conn: sqlite3.Connection, user, row: sqlite3.Row) -> None:
        ways, state = json.loads(row["ways"]), traffic.state_in(traffic.row_of(conn), time.time())
        conn.rollback()
        if state == traffic.PROTECT:
            return
        if not ways:
            ways, later, pause = self.second_turn(row, json.loads(row["later"]))
            if not ways:
                return self.end(conn, row, "failed", row["reason"] or "not_found")
            self.change(conn, row, ways=json.dumps(ways, ensure_ascii=False), later=json.dumps(later), not_before=pause)
            return
        way, rest = ways[0], ways[1:]
        if way["by"] == PACKAGE and state != traffic.QUIET and catalogues.stamp(self.clock() - PATIENCE_SECONDS) < row["created_at"]:
            return
        if way["by"] in (TORRENT, PACKAGE) and self.transfers(conn) >= TRANSFERS:
            return
        work = json.loads(row["work"])
        if way["by"] == SOURCE_Z and not way.get("is_poor"):
            found = self.at_source_z(conn, user, work, way.get("without"))
            if isinstance(found, float) and row["created_at"] > catalogues.stamp(self.clock() - LONGEST_BUSY):
                self.change(conn, row, not_before=self.clock() + found)
                return
            if isinstance(found, float):
                found = "unavailable"
            if isinstance(found, str):
                if found == "no_downloads_left":
                    self.change(conn, row, way=json.dumps(way), ways=json.dumps(rest, ensure_ascii=False))
                    return self.failed(conn, conn.execute("SELECT * FROM orders WHERE id=?", (row["id"],)).fetchone(), found)
                self.change(conn, row, ways=json.dumps(rest, ensure_ascii=False), reason=found)
                return self.next_way(conn, user, conn.execute("SELECT * FROM orders WHERE id=?", (row["id"],)).fetchone())
            way = {**way, "edition": {"way": {"mode": "zlive", "id": found["id"]}, "year": found.get("year"), "language": tongue_of(found.get("language")), "size": found["size"] or None, "isbns": []}}
        edition, is_choosy = way["edition"], work["kind"] != "article" and not way.get("is_poor")
        try:
            arrival = arrivals.ask(self.api, conn, user, {"result": edition["way"], "details": details_of(work, edition)}, way.get("job"), is_choosy)
        except self.api.ApiError as refused:
            if refused.status == 429:
                self.change(conn, row, not_before=self.clock() + AGAIN_SECONDS / 10)
                return
            raise
        kept = self.change(conn, row, arrival_id=arrival["id"], way=json.dumps({**way, "began": self.clock()}, ensure_ascii=False), ways=json.dumps(rest, ensure_ascii=False), not_before=None, tried=row["tried"] + 1)
        if not kept:
            if job := arrivals.drop(self.api, conn, user["id"], arrival["id"]):
                self.arrivals.cancel(user["id"], job)
            return
        self.arrivals.wake()

    def transfers(self, conn: sqlite3.Connection) -> int:
        return conn.execute("SELECT count(*) FROM orders WHERE state='coming' AND arrival_id IS NOT NULL AND json_extract(way,'$.by') IN (?,?)", (TORRENT, PACKAGE)).fetchone()[0]

    def at_source_z(self, conn: sqlite3.Connection, user, work: dict[str, Any], without: str | None = None) -> dict[str, Any] | str | float:
        client, limit = self.api.legacy_client_id(user), self.api.live_limit_of(conn, user)
        most = int(self.api.setting(conn, "upload_max_bytes", self.api.GiB) or self.api.GiB)
        conn.rollback()
        status, said = self.service.call(client, "GET", "/api/live/status", more={"X-Swarmholler-Live-Limit": str(limit)} if limit is not None else {})
        if status != 200 or said.get("available") != "ready" or not said.get("downloads_enabled"):
            return "off"
        left = (said.get("allowance") or {}).get("remaining")
        if left is not None and 0 <= left < KEEP_LEFT:
            return "no_downloads_left"
        author = doors.family_of(next(iter(catalogues.NAMES.split(work["author"])), ""))
        title = doors.TAIL.sub("", work["title"]) or work["title"]
        status, answer = self.service.call(client, "GET", f"/api/live/search?{urllib.parse.urlencode({'q': f'{title} {author}'.strip()[:180]})}", seconds=arrivals.FILE_SECONDS)
        pause = answer.get("retry_after")
        if status == 429 and isinstance(pause, (int, float)) and pause <= LONGEST_PAUSE:
            return max(1.0, float(pause))
        rows = answer.get("rows")
        if status != 200 or not isinstance(rows, list):
            return "unavailable"
        return best_live([one for one in rows if one.get("id") != without], work, most) or "not_found"

    def note(self, conn: sqlite3.Connection, row: sqlite3.Row, result: str) -> None:
        way = json.loads(row["way"] or "{}")
        if not way:
            return
        edition = way.get("edition") or {}
        now = self.clock()
        with vault.writing(conn):
            conn.execute(
                "INSERT OR REPLACE INTO way_results(way,place,tried_at,seconds,bytes,seeds,result) VALUES(?,?,?,?,?,?,?)",
                (way["by"], place_of(way), catalogues.stamp(now), round(now - way.get("began", now), 1), edition.get("size"), edition.get("seeds"), result))
        LOG.info("order %s: %s %s after %.0f s", row["id"][:8], way["by"], result, now - way.get("began", now))

    def end(self, conn: sqlite3.Connection, row: sqlite3.Row, state: str, reason: str | None, item: str | None = None) -> None:
        self._heard.pop(row["id"], None)
        if self.change(conn, row, state=state, reason=reason, item_id=item, arrival_id=None, changed_at=catalogues.stamp(self.clock())):
            with vault.writing(conn):
                self.api.audit(conn, row["user_id"], f"order.{state}", "work", row["work_id"], {"reason": reason} if reason else {"item": item})
