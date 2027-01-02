import json
import logging
import sqlite3
import tempfile
import threading
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import archive_map
import sg_tunnel

LOG = logging.getLogger("swarmholler.seeds")
FRESH = timedelta(days=7)
WAIT = 12 * 3600
FIRST_WAIT = 600
TIMEOUT = 900
STILL_SEEDED = 0.5


def _now():
    return datetime.now(timezone.utc)


def is_due(db_path=None, now=None):
    path = Path(db_path or archive_map.DB).resolve()
    if not path.is_file():
        return False
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            last = db.execute("select max(stats_scraped_at) from release_stats").fetchone()[0]
    except sqlite3.Error:
        return False
    if last is None:
        return False
    try:
        then = datetime.fromisoformat(last[:19]).replace(tzinfo=timezone.utc)
    except ValueError:
        return True
    return (now or _now()) - then >= FRESH


def read(path, asked):
    found = json.loads(Path(path).read_bytes())
    if not isinstance(found, dict):
        raise ValueError("The seed counts are not readable")
    counts = {}
    for btih, row in found.items():
        if btih in asked and isinstance(row, list) and len(row) == 3 and all(type(n) is int and 0 <= n < 10**9 for n in row):
            counts[btih] = tuple(row)
    return counts


def refresh(db_path=None, fetch=None, now=None):
    path = Path(db_path or archive_map.DB).resolve()
    with closing(sqlite3.connect(path, timeout=30)) as db:
        before = dict(db.execute("select btih,seeders from release_stats where length(btih)=40"))
        if not before:
            return 0
        with tempfile.TemporaryDirectory(prefix="swarmholler-seeds-") as folder:
            payload = Path(folder) / "counts"
            (fetch or sg_tunnel.fetch_seeds)(sorted(before), payload, TIMEOUT)
            counts = read(payload, before)
        seeded = [btih for btih in counts if before[btih] > 0]
        still = sum(counts[btih][0] > 0 for btih in seeded)
        if not counts or still < STILL_SEEDED * len(seeded):
            raise ValueError(f"The tracker knows only {still} of {len(seeded)} releases that had seeds")
        stamp = (now or _now()).strftime("%Y-%m-%dT%H:%M:%S")
        with db:
            db.executemany(
                "update release_stats set seeders=?,completed=?,leechers=?,stats_scraped_at=? where btih=?",
                [(*row, stamp, btih) for btih, row in counts.items()],
            )
    return len(counts)


def keep_fresh(stop, first_wait=FIRST_WAIT, wait=WAIT):
    pause = first_wait
    while not stop.wait(pause):
        pause = wait
        if not (sg_tunnel.enabled() and is_due()):
            continue
        try:
            LOG.info("fresh seed counts for %s releases", refresh())
        except Exception as exc:
            LOG.warning("no fresh seed counts: %s", exc)


def start():
    stop = threading.Event()
    threading.Thread(target=keep_fresh, args=(stop,), name="swarmholler-seeds", daemon=True).start()
    return stop
