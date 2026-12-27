from __future__ import annotations

import contextlib
import threading
import time
from pathlib import Path

from repository_commands import Commands, Trouble, end_tree

IDLE_SECONDS = 30
ANSWER_SECONDS = 30
MOST_READERS = 6
AT_ONCE = 200
KIND = {"40000": "folder", "120000": "link", "160000": "module"}


class Reader:
    def __init__(self, commands: Commands, place: Path):
        self.child = commands.open_git(place, "cat-file", "--batch-command")
        self.lock = threading.Lock()
        self.used = time.monotonic()

    @property
    def is_alive(self) -> bool:
        return self.child.poll() is None

    def close(self) -> None:
        end_tree(self.child)
        for stream in (self.child.stdin, self.child.stdout):
            with contextlib.suppress(OSError):
                stream.close()

    def ask(self, lines: list[str]) -> None:
        self.child.stdin.write("".join(f"{line}\n" for line in lines).encode("utf-8"))
        self.child.stdin.flush()

    def head(self) -> tuple[str, str, int] | None:
        line = self.child.stdout.readline()
        if not line.endswith(b"\n"):
            raise Trouble("failed", "the reader of a copy ended")
        facts = line.split()
        return (facts[0].decode(), facts[1].decode(), int(facts[2])) if len(facts) == 3 and facts[2].isdigit() else None

    def facts(self, names: list[str]) -> list[tuple[str, str, int] | None]:
        found: list[tuple[str, str, int] | None] = []
        for start in range(0, len(names), AT_ONCE):
            part = names[start:start + AT_ONCE]
            self.ask([f"info {name}" for name in part])
            found += [self.head() for _ in part]
        return found

    def contents(self, name: str) -> bytes:
        self.ask([f"contents {name}"])
        head = self.head()
        if head is None:
            raise Trouble("not_found", "nothing has this name")
        data = self.child.stdout.read(head[2] + 1)
        if len(data) != head[2] + 1:
            raise Trouble("failed", "the reader of a copy ended")
        return data[:-1]

    def folder(self, name: str, width: int) -> list[dict]:
        data, entries, ids, at = self.contents(name), [], [], 0
        while at < len(data):
            end = data.index(b"\0", at)
            mode, _, title = data[at:end].partition(b" ")
            entries.append({"name": title.decode("utf-8", "replace"), "kind": KIND.get(mode.decode(), "file"), "size": None})
            ids.append(data[end + 1:end + 1 + width].hex())
            at = end + 1 + width
        files = [index for index, entry in enumerate(entries) if entry["kind"] in ("file", "link")]
        for index, facts in zip(files, self.facts([ids[index] for index in files])):
            entries[index]["size"] = facts[2] if facts else None
        return sorted(entries, key=lambda entry: (entry["kind"] != "folder", entry["name"].lower(), entry["name"]))


class Readers:
    def __init__(self):
        self.lock = threading.Lock()
        self.open: dict[Path, Reader] = {}
        self.timer: threading.Timer | None = None

    def take(self, commands: Commands, place: Path) -> Reader:
        with self.lock:
            reader = self.open.get(place)
            if reader is None or not reader.is_alive:
                if reader:
                    reader.close()
                reader = self.open[place] = Reader(commands, place)
            reader.used = time.monotonic()
            idle = sorted((entry for entry in self.open.items() if entry[1] is not reader), key=lambda entry: entry[1].used)
            for old, _ in idle[:max(0, len(self.open) - MOST_READERS)]:
                self.drop(old)
            if self.timer is None:
                self.watch()
            return reader

    def drop(self, place: Path) -> None:
        reader = self.open.get(place)
        if reader and reader.lock.acquire(blocking=False):
            try:
                self.open.pop(place).close()
            finally:
                reader.lock.release()

    def watch(self) -> None:
        self.timer = threading.Timer(IDLE_SECONDS / 2, self.close_idle)
        self.timer.daemon = True
        self.timer.start()

    def close_idle(self) -> None:
        with self.lock:
            for place, reader in list(self.open.items()):
                if time.monotonic() - reader.used >= IDLE_SECONDS:
                    self.drop(place)
            self.timer = None
            if self.open:
                self.watch()

    def close(self, place: Path) -> None:
        with self.lock:
            self.drop(place)

    @contextlib.contextmanager
    def reading(self, commands: Commands, place: Path):
        reader = self.take(commands, place)
        with reader.lock:
            limit = threading.Timer(ANSWER_SECONDS, end_tree, (reader.child,))
            limit.daemon = True
            limit.start()
            try:
                yield reader
            except OSError as failure:
                raise Trouble("failed", type(failure).__name__) from None
            finally:
                limit.cancel()
                reader.used = time.monotonic()
