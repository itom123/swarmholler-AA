from __future__ import annotations

import os
import sys
import threading
import time
import traceback

import traffic

CHECK_SECONDS = 15
SILENT_SECONDS = 600
RESTART_CODE = 75


class Watched(threading.Thread):
    def __init__(self, name: str):
        super().__init__(name=name, daemon=True)
        self.finished = False
        self.last_sign = time.monotonic()

    def beat(self) -> None:
        self.last_sign = time.monotonic()

    def silent_for(self) -> float:
        return time.monotonic() - self.last_sign

    def rest(self, halt: threading.Event, seconds: float) -> None:
        until = time.monotonic() + seconds
        while not halt.is_set() and time.monotonic() < until:
            self.beat()
            halt.wait(min(5.0, max(0.01, until - time.monotonic())))
        self.beat()

    def wait_for_a_ticket(self, halt: threading.Event, rank: int = traffic.BETTER, seconds: float = 2.0) -> bool:
        while not halt.is_set():
            if traffic.may_begin(rank):
                return True
            self.rest(halt, seconds)
        return False

    def interrupt(self) -> None:
        pass


def restart_worker() -> None:
    sys.stdout.flush()
    os._exit(RESTART_CODE)


class Watchdog(threading.Thread):
    def __init__(self, makers: dict, give_up=restart_worker):
        super().__init__(name="watchdog", daemon=True)
        self.makers = makers
        self.give_up = give_up
        self.halt = threading.Event()
        self.interrupted: dict[str, Watched] = {}
        self.workers: dict[str, Watched] = {}

    def begin(self, name: str) -> None:
        self.workers[name] = self.makers[name]()
        self.workers[name].start()

    def check(self) -> None:
        for name, worker in list(self.workers.items()):
            if worker.finished:
                continue
            if not worker.is_alive():
                print(f"watchdog: {name} had stopped and is started again", flush=True)
                self.begin(name)
            elif worker.silent_for() < SILENT_SECONDS:
                self.interrupted.pop(name, None)
            elif self.interrupted.get(name) is not worker:
                print(f"watchdog: {name} is stuck for {worker.silent_for():.0f}s and is interrupted", flush=True)
                self.interrupted[name] = worker
                worker.interrupt()
            elif worker.silent_for() >= 2 * SILENT_SECONDS:
                print(f"watchdog: {name} does not react, the worker starts again", flush=True)
                self.give_up()

    def run(self) -> None:
        for name in self.makers:
            self.begin(name)
        while not self.halt.wait(CHECK_SECONDS):
            try:
                self.check()
            except Exception:
                sys.stderr.write(traceback.format_exc())
