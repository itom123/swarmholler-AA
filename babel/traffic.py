from __future__ import annotations

import contextlib
import ctypes
import functools
import json
import os
import re
import shutil
import sqlite3
import sys
import threading
import time
import traceback
from collections import Counter, deque
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import NamedTuple

QUIET, NORMAL, BUSY, PROTECT = STATES = ("quiet", "normal", "busy", "protect")
WAITED_FOR, ORDERED, BETTER, GROWS = 1, 2, 3, 4
OPEN = {QUIET: GROWS, NORMAL: BETTER, BUSY: ORDERED, PROTECT: WAITED_FOR}


class Places(NamedTuple):
    heavy: int
    light: int


PLACES = {QUIET: Places(3, 8), NORMAL: Places(2, 4), BUSY: Places(1, 2), PROTECT: Places(0, 2)}

GIB = 1024 ** 3
LOOK_SECONDS = 10
CALM_SECONDS = 300
LOST_SECONDS = 120
HERE_SECONDS = 600
SEEN_SECONDS = 60
ALONE_SECONDS = 3600
WATCH_SECONDS = 3 * 86400
FREE_SECONDS = 3600
STEP_UP_SECONDS = 6 * 3600
WISH_SECONDS = 15
FORGET_SECONDS = 900
LEARN_SECONDS = 86400
NEW_SECONDS = 86400
MOST_NEW = 40
LEAST_MEMORY = 8 * GIB
LEAST_RESERVE = 16 * GIB
LEAST_SPACE = 50 * GIB
LEAST_SYSTEM_SPACE = 20 * GIB
FULL_LOAD, HIGH_LOAD, LOW_LOAD = 0.85, 0.65, 0.5
LOOKS_OF_A_MINUTE = 6
LOOKS_OF_THE_LOAD = 3
KEPT_DAYS, LEARNED_DAYS, LEAST_DAYS = 35, 28, 14
QUIET_HOURS = 6
DATABASE = "user-library.sqlite3"
ALONE = re.compile(r"/api/v2/(?:client-state|desk/(?:answers|agents)|police/\w+|tablet/notebooks?)|/api/jobs|/api/live/status|/status")

WANTED_FIRST = "COALESCE((SELECT w.rank FROM wanted_books w WHERE w.sha256={}),9)"
WANTED = (
    "SELECT sha256, MIN(rank) AS rank FROM ("
    f"SELECT sha256, {WAITED_FOR} AS rank FROM presence WHERE sha256 IS NOT NULL AND seen_at>=:here "
    f"UNION ALL SELECT sha256, {ORDERED} FROM (SELECT f.sha256, count(*) OVER (PARTITION BY i.owner_id) AS together FROM items i JOIN item_files f ON f.item_id=i.id "
    "WHERE i.created_at>=:new AND i.deleted_at IS NULL AND json_extract(i.extra,'$.source') IS NULL AND NOT EXISTS (SELECT 1 FROM reading_room_assets a WHERE a.item_id=i.id)) WHERE together<=:most"
    ") GROUP BY sha256"
)
QUEUES = {
    "details": "SELECT count(*) FROM enrichment_jobs WHERE status='queued' AND available_at<=:now",
    "scans": "SELECT (SELECT count(*) FROM full_texts WHERE status IN ('scan','read'))+(SELECT count(*) FROM ocr_jobs WHERE status='queued')",
    "forms": "SELECT count(*) FROM page_cuts WHERE status='queued'",
    "covers": "SELECT count(*) FROM covers WHERE status='queued'",
}


class Usual(NamedTuple):
    quiet: frozenset[int]
    busy: frozenset[int]


FIRST_GUESS = Usual(frozenset(range(5, 11)), frozenset((15, 16, 17, 18, 21, 22, 23, 0, 1)))


class Look(NamedTuple):
    load: float = 0.0
    least_load: float = 0.0
    memory: int = 1 << 50
    reserve: int = 1 << 50
    space: int = 1 << 50
    system_space: int = 1 << 50
    members: int = 0
    alone_for: float = 0.0
    hour: int = 12


class Said(NamedTuple):
    state: str
    reason: str
    amount: float | None = None


def judge(look: Look, usual: Usual = FIRST_GUESS) -> Said:
    for have, least, reason in (
            (look.memory, LEAST_MEMORY, "memory"), (look.reserve, LEAST_RESERVE, "reserve"),
            (look.space, LEAST_SPACE, "space"), (look.system_space, LEAST_SYSTEM_SPACE, "system_space")):
        if have < least:
            return Said(PROTECT, reason, round(have / GIB, 1))
    if look.least_load > FULL_LOAD:
        return Said(PROTECT, "load", round(look.least_load, 2))
    if look.members >= 2:
        return Said(BUSY, "members", look.members)
    if look.load > HIGH_LOAD:
        return Said(BUSY, "load", round(look.load, 2))
    if look.members and look.hour in usual.busy:
        return Said(BUSY, "usual", look.members)
    if not look.members and look.load < LOW_LOAD and (look.hour in usual.quiet or look.alone_for >= ALONE_SECONDS):
        return Said(QUIET, "nobody")
    return Said(NORMAL, "members", look.members) if look.members else Said(NORMAL, "nobody")


def strictness(said: Said) -> int:
    return STATES.index(said.state)


class Mood:
    def __init__(self, now: float):
        self.said, self.since = Said(NORMAL, "nobody"), now
        self.calm_since: float | None = None
        self.calmer = self.said

    def follow(self, said: Said, now: float) -> Said:
        if strictness(said) >= strictness(self.said):
            return self.become(said, now)
        if self.calm_since is None:
            self.calm_since, self.calmer = now, said
        elif strictness(said) >= strictness(self.calmer):
            self.calmer = said
        return self.become(self.calmer, now) if now - self.calm_since >= CALM_SECONDS else self.said

    def become(self, said: Said, now: float) -> Said:
        if said.state != self.said.state:
            self.since = now
        self.said, self.calm_since = said, None
        return said


class Ticket(NamedTuple):
    is_heavy: bool
    is_alone: bool


class Wish(NamedTuple):
    rank: int
    is_heavy: bool
    is_alone: bool
    since: float
    asked_at: float

    def place(self, now: float) -> tuple[int, float]:
        steps = int(max(0.0, now - self.since) // STEP_UP_SECONDS)
        return (self.rank if self.rank <= ORDERED else max(ORDERED, self.rank - steps)), self.since


class Control:
    def __init__(self, clock: Callable[[], float] = time.time, only_watches: bool = False, waits: dict[str, float] | None = None):
        self.clock, self.only_watches = clock, only_watches
        self.state, self.is_free = NORMAL, False
        self.lock = threading.Lock()
        self.tickets: dict[str, Ticket] = {}
        self.wishes: dict[tuple[str, int], Wish] = {}
        self.waits, self.waits_until = dict(waits or {}), clock() + FORGET_SECONDS
        self.begun = self.waited = 0

    def rules(self) -> tuple[int, Places]:
        state = QUIET if self.is_free and self.state != PROTECT else self.state
        return OPEN[state], PLACES[state]

    def is_open(self, wish: Wish, now: float) -> bool:
        rank, places = self.rules()
        return wish.place(now)[0] <= rank and places[not wish.is_heavy] > 0

    def has_place(self, wish: Wish) -> bool:
        taken = [ticket for ticket in self.tickets.values() if ticket.is_heavy == wish.is_heavy]
        if wish.is_heavy and (wish.is_alone and taken or any(ticket.is_alone for ticket in taken)):
            return False
        return len(taken) < self.rules()[1][not wish.is_heavy]

    def is_first(self, name: str, wish: Wish, now: float) -> bool:
        return not any(
            other.is_heavy == wish.is_heavy and now - other.asked_at <= WISH_SECONDS and self.is_open(other, now) and other.place(now) < wish.place(now)
            for (called, _), other in self.wishes.items() if called != name)

    def ask(self, name: str, rank: int = BETTER, is_heavy: bool = False, is_alone: bool = False) -> bool:
        with self.lock:
            if name in self.tickets:
                return True
            now, key = self.clock(), (name, rank)
            before = self.wishes.get(key)
            wish = Wish(rank, is_heavy, is_alone, before.since if before else min(self.waits.pop(f"{name}/{rank}", now), now), now)
            may_begin = self.is_open(wish, now) and self.has_place(wish) and self.is_first(name, wish, now)
            self.waited += not may_begin and before is None
            if not may_begin and not self.only_watches:
                self.wishes[key] = wish
                return False
            self.wishes.pop(key, None)
            self.tickets[name] = Ticket(is_heavy, is_alone)
            self.begun += 1
            return True

    def give_back(self, name: str) -> None:
        with self.lock:
            self.tickets.pop(name, None)

    def waiting(self) -> dict[str, float]:
        with self.lock:
            now = self.clock()
            self.wishes = {key: wish for key, wish in self.wishes.items() if now - wish.asked_at <= FORGET_SECONDS}
            if now > self.waits_until:
                self.waits.clear()
            return {**self.waits, **{f"{name}/{rank}": wish.since for (name, rank), wish in self.wishes.items()}}

    def counts(self) -> tuple[int, int]:
        with self.lock:
            counted, self.begun, self.waited = (self.begun, self.waited), 0, 0
            return counted


CONTROL: Control | None = None


def may_begin(rank: int = BETTER, is_heavy: bool = False, is_alone: bool = False) -> bool:
    return CONTROL is None or CONTROL.ask(threading.current_thread().name, rank, is_heavy, is_alone)


def give_back() -> None:
    if CONTROL is not None:
        CONTROL.give_back(threading.current_thread().name)


def one_piece(work):
    @functools.wraps(work)
    def piece(*args, **kwargs):
        try:
            return work(*args, **kwargs)
        finally:
            give_back()

    return piece


def rank_of(conn: sqlite3.Connection, sha256: str | None, rank: int = BETTER) -> int:
    row = conn.execute("SELECT rank FROM wanted_books WHERE sha256=?", (sha256,)).fetchone()
    return min(rank, row[0]) if row else rank


def threads_for_work(count: int, chosen: str = "") -> list[int]:
    if chosen:
        named: set[int] = set()
        for part in chosen.split(","):
            first, _, last = part.strip().partition("-")
            named.update(range(int(first), int(last or first) + 1))
        return sorted(number for number in named if 0 <= number < min(count, 64))
    return list(range(count // 2, count // 2 + count // 3)) if 8 <= count <= 64 else []


def work_mask() -> int:
    try:
        return sum(1 << number for number in threads_for_work(os.cpu_count() or 0, os.environ.get("BABEL_WORK_THREADS", "").strip()))
    except ValueError:
        return 0


def keep_off_other_threads() -> bool:
    mask = work_mask()
    if sys.platform != "win32" or not mask:
        return False
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.SetProcessAffinityMask.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    return bool(kernel.SetProcessAffinityMask(kernel.GetCurrentProcess(), mask))


class _Memory(ctypes.Structure):
    _fields_ = [("length", ctypes.c_uint32), ("used_share", ctypes.c_uint32)] + [
        (name, ctypes.c_uint64) for name in ("memory", "free_memory", "most", "reserve", "space", "free_space", "extended")]


class Meter:
    def __init__(self, data: Path):
        self.data = data
        self.loads: deque[float] = deque(maxlen=LOOKS_OF_A_MINUTE)
        self.before: tuple[int, int] | None = None

    def times(self) -> tuple[int, int]:
        idle, kernel_time, user = (ctypes.c_uint64() for _ in range(3))
        ctypes.WinDLL("kernel32").GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel_time), ctypes.byref(user))
        return idle.value, kernel_time.value + user.value

    def measured(self) -> dict[str, float]:
        found: dict[str, float] = {"space": shutil.disk_usage(self.data).free}
        if sys.platform != "win32":
            return found
        found["system_space"] = shutil.disk_usage(os.environ.get("SYSTEMDRIVE", "C:") + "\\").free
        memory = _Memory(length=ctypes.sizeof(_Memory))
        if ctypes.WinDLL("kernel32").GlobalMemoryStatusEx(ctypes.byref(memory)):
            found.update(memory=memory.free_memory, reserve=memory.reserve)
        idle, whole = self.times()
        if self.before and whole > self.before[1]:
            self.loads.append(min(1.0, max(0.0, 1 - (idle - self.before[0]) / (whole - self.before[1]))))
        self.before = idle, whole
        if recent := list(self.loads)[-LOOKS_OF_THE_LOAD:]:
            found["load"] = sum(recent) / len(recent)
        if len(self.loads) == LOOKS_OF_A_MINUTE:
            found["least_load"] = min(self.loads)
        return found


def visitors(conn: sqlite3.Connection, now: float) -> dict[str, float]:
    row = conn.execute("SELECT count(CASE WHEN seen_at>=? THEN 1 END) AS members, MAX(seen_at) AS last FROM presence", (now - HERE_SECONDS,)).fetchone()
    return {"members": row["members"], "alone_for": now - (row["last"] or 0)}


def learned(hours: Iterable[tuple[str, int]]) -> Usual:
    days: set[str] = set()
    visits: Counter[int] = Counter()
    for hour, members in hours:
        days.add(hour[:10])
        visits[int(hour[11:13])] += min(members, 3)
    if len(days) < LEAST_DAYS or not visits.total():
        return FIRST_GUESS
    first = min(range(24), key=lambda start: sum(visits[(start + step) % 24] for step in range(QUIET_HOURS)))
    quiet = frozenset((first + step) % 24 for step in range(QUIET_HOURS))
    often = visits.total() / 24 * 2
    return Usual(quiet, frozenset(hour for hour in range(24) if visits[hour] >= often) - quiet)


def set_wanted(conn: sqlite3.Connection, now: float) -> None:
    new = (datetime.fromtimestamp(now, timezone.utc) - timedelta(seconds=NEW_SECONDS)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    wanted = {row["sha256"]: row["rank"] for row in conn.execute(WANTED, {"here": now - HERE_SECONDS, "new": new, "most": MOST_NEW})}
    known = {row["sha256"]: row["rank"] for row in conn.execute("SELECT sha256, rank FROM wanted_books")}
    if wanted != known:
        conn.executemany("DELETE FROM wanted_books WHERE sha256=?", [(sha256,) for sha256 in known.keys() - wanted.keys()])
        conn.executemany("INSERT INTO wanted_books(sha256,rank) VALUES(?,?) ON CONFLICT(sha256) DO UPDATE SET rank=excluded.rank", [pair for pair in wanted.items() if known.get(pair[0]) != pair[1]])


def row_of(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM traffic WHERE id=1").fetchone()


def state_in(row: sqlite3.Row | None, now: float) -> str:
    if not row or now - row["seen_at"] > LOST_SECONDS:
        return NORMAL
    return QUIET if row["free_until"] > now and row["state"] != PROTECT else row["state"]


def may_run(data: Path, rank: int, now: float | None = None) -> bool:
    now, place = now or time.time(), Path(data) / DATABASE
    if not place.is_file():
        return True
    try:
        with contextlib.closing(sqlite3.connect(f"{place.as_uri()}?mode=ro", uri=True, timeout=5)) as conn:
            conn.row_factory = sqlite3.Row
            row = row_of(conn)
    except sqlite3.Error:
        return rank <= OPEN[NORMAL]
    return not controls(row, now) or rank <= OPEN[state_in(row, now)]


class Visits:
    def __init__(self, clock: Callable[[], float] = time.time):
        self.clock, self.seen, self.lock = clock, {}, threading.Lock()

    def note(self, connect: Callable[[], sqlite3.Connection], user_id: int, address: str = "", sha256: str | None = None) -> None:
        if ALONE.fullmatch(address):
            return
        now = self.clock()
        with self.lock:
            if now - self.seen.get((user_id, sha256), 0) < SEEN_SECONDS:
                return
            self.seen = {key: at for key, at in self.seen.items() if now - at < SEEN_SECONDS} | {(user_id, sha256): now, (user_id, None): now}
        with contextlib.suppress(sqlite3.Error), contextlib.closing(connect()) as conn:
            conn.execute("PRAGMA busy_timeout=300")
            conn.execute(
                "INSERT INTO presence(user_id,seen_at,sha256) VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET seen_at=excluded.seen_at, sha256=COALESCE(excluded.sha256,sha256)", (user_id, int(now), sha256))
            conn.commit()


VISITS = Visits()


def controls(row: sqlite3.Row | None, now: float) -> bool:
    chosen = os.environ.get("BABEL_TRAFFIC", "")
    return chosen == "on" or chosen != "watch" and row is not None and now >= row["controls_from"]


def run_everything(conn: sqlite3.Connection, is_on: bool, now: float) -> None:
    conn.execute(
        "INSERT INTO traffic(id,state,reason,since,seen_at,controls_from,free_until) VALUES(1,'normal','nobody',?1,0,?2,?3) ON CONFLICT(id) DO UPDATE SET free_until=excluded.free_until",
        (int(now), int(now + WATCH_SECONDS), int(now + FREE_SECONDS) if is_on else 0))


def shown(conn: sqlite3.Connection, now_iso: str, now: float | None = None) -> dict | None:
    now = now or time.time()
    row = row_of(conn)
    if not row or now - row["seen_at"] > LOST_SECONDS:
        return None
    queues = {name: conn.execute(asked, {"now": now_iso} if ":now" in asked else {}).fetchone()[0] for name, asked in QUEUES.items()}
    return {
        "state": row["state"], "reason": row["reason"], "amount": row["amount"],
        "freeUntil": row["free_until"] * 1000 if row["free_until"] > now else None,
        "controlsFrom": None if controls(row, now) else row["controls_from"] * 1000,
        "queues": {name: count for name, count in queues.items() if count},
    }


class Keeper(threading.Thread):
    def __init__(self, connect: Callable[[], sqlite3.Connection], data: Path):
        super().__init__(name="traffic", daemon=True)
        self.connect, self.meter = connect, Meter(data)
        self.halt = threading.Event()
        now = time.time()
        self.mood, self.usual, self.learn_at = Mood(now), FIRST_GUESS, 0.0
        with contextlib.closing(connect()) as conn:
            row = row_of(conn)
            waits = json.loads(row["waits"]) if row else {}
            if row and now - row["seen_at"] <= LOST_SECONDS:
                self.mood.said, self.mood.since = Said(row["state"], row["reason"], row["amount"]), row["since"]
        self.control = Control(only_watches=not controls(row, now), waits=waits)
        self.control.state = self.mood.said.state

    def learn(self, conn: sqlite3.Connection, now: float) -> None:
        if now < self.learn_at:
            return
        self.learn_at = now + LEARN_SECONDS
        conn.execute("DELETE FROM traffic_hours WHERE hour<?", (hour_of(now - KEPT_DAYS * 86400),))
        self.usual = learned((row["hour"], row["members"]) for row in conn.execute("SELECT hour, members FROM traffic_hours WHERE hour>=?", (hour_of(now - LEARNED_DAYS * 86400),)))

    def turn(self, conn: sqlite3.Connection, now: float) -> None:
        look = Look(**self.meter.measured(), **visitors(conn, now), hour=datetime.fromtimestamp(now).hour)
        before = self.mood.said
        said = self.mood.follow(judge(look, self.usual), now)
        row = row_of(conn)
        self.control.state = said.state
        self.control.is_free = bool(row and row["free_until"] > now)
        if self.control.only_watches and controls(row, now):
            self.control.only_watches = False
            print("traffic: the days of watching are over, the control begins", flush=True)
        if said.state != before.state:
            print(f"traffic: {said.state}, {said.reason}{'' if said.amount is None else f' {said.amount:g}'}", flush=True)
        begun, waited = self.control.counts()
        self.learn(conn, now)
        conn.execute(
            "INSERT INTO traffic(id,state,reason,amount,since,seen_at,controls_from,waits) VALUES(1,?,?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET state=excluded.state, reason=excluded.reason, amount=excluded.amount, since=excluded.since, seen_at=excluded.seen_at, waits=excluded.waits",
            (*said, int(self.mood.since), int(now), int(now + WATCH_SECONDS), json.dumps(self.control.waiting())))
        conn.execute(
            f"INSERT INTO traffic_hours(hour,members,{said.state},begun,waited) VALUES(?,?,?,?,?) "
            f"ON CONFLICT(hour) DO UPDATE SET members=MAX(members,excluded.members), {said.state}={said.state}+excluded.{said.state}, begun=begun+excluded.begun, waited=waited+excluded.waited",
            (hour_of(now), look.members, LOOK_SECONDS, begun, waited))
        set_wanted(conn, now)
        conn.commit()

    def run(self) -> None:
        while not self.halt.is_set():
            try:
                with contextlib.closing(self.connect()) as conn:
                    while not self.halt.is_set():
                        self.turn(conn, time.time())
                        self.halt.wait(LOOK_SECONDS)
            except Exception:
                sys.stderr.write(traceback.format_exc())
                self.control.state = NORMAL
                self.halt.wait(LOOK_SECONDS)


def hour_of(moment: float) -> str:
    return datetime.fromtimestamp(moment).strftime("%Y-%m-%dT%H")


def start(connect: Callable[[], sqlite3.Connection], data: Path) -> str:
    global CONTROL
    is_kept = keep_off_other_threads()
    if os.environ.get("BABEL_TRAFFIC") == "off":
        return "off"
    keeper = Keeper(connect, data)
    CONTROL = keeper.control
    keeper.start()
    return ("watching" if CONTROL.only_watches else "on") + (", with threads of its own" if is_kept else "")
