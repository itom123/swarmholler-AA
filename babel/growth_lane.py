from __future__ import annotations

import contextlib
import os
import sys
import threading
import time
import traceback
from collections.abc import Iterator
from datetime import datetime, timezone

import server  # isort: skip
import growth
import measure
import traffic
from watchdog import Watched

IDLE_SECONDS = 1800
AGAIN_SECONDS = 86400
PAUSE_SECONDS = 1


def is_on() -> bool:
    return os.environ.get("BABEL_GROWTH", "1") != "0"


class Stopped(Exception):
    pass


class Lane(Watched):
    def __init__(self, context):
        super().__init__("growth")
        self.context = context
        self.halt = threading.Event()
        self.looked: dict[int, float] = {}

    @contextlib.contextmanager
    def piece(self) -> Iterator[None]:
        self.beat()
        if not self.wait_for_a_ticket(self.halt, traffic.GROWS):
            raise Stopped
        try:
            yield
        finally:
            traffic.give_back()
        self.halt.wait(PAUSE_SECONDS)

    def round(self, conn) -> int:
        count = 0
        for user in growth.readers(conn, datetime.now(timezone.utc)):
            if time.monotonic() - self.looked.get(user["id"], -AGAIN_SECONDS) < AGAIN_SECONDS:
                continue
            try:
                count += growth.suggest(self.context, conn, user, self.piece) is not None
            except (server.ApiError, OSError) as trouble:
                print(f"growth: the catalogues did not answer: {type(trouble).__name__}", flush=True)
                continue
            except Stopped:
                raise
            except Exception:
                sys.stderr.write(traceback.format_exc())
            finally:
                conn.rollback()
            self.looked[user["id"]] = time.monotonic()
        if measure.month(self.context, conn, self.piece):
            print("growth: the topics of this month are measured", flush=True)
        return count

    def run(self) -> None:
        while not self.halt.is_set():
            try:
                with contextlib.closing(server.db()) as conn:
                    if count := self.round(conn):
                        print(f"growth: {count} members have a new suggestion", flush=True)
            except Stopped:
                break
            except (server.ApiError, OSError, ValueError) as trouble:
                print(f"growth: the catalogues did not answer: {type(trouble).__name__}", flush=True)
            except Exception:
                sys.stderr.write(traceback.format_exc())
            self.rest(self.halt, IDLE_SECONDS)
        self.finished = True


def make_lane() -> Lane:
    return Lane(server.HERE)
