from __future__ import annotations

import os
import re
import shutil
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from repository_commands import Commands, Trouble

FETCH_SECONDS = 6 * 3600
LOOK_SECONDS = 120
CHECK_SECONDS = 3 * 3600
MANY_PACKS = 15
KINDS = ("heads", "tags", "wiki")
ATTRIBUTES = "* -export-ignore -export-subst -text -ident -filter -working-tree-encoding\n"
COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
KEPT = re.compile(r"refs/kept/(heads|tags|wiki)/(.+)/(\d{8}T\d{6}\d{6}Z)-(replaced|deleted|left)")
SHARE = re.compile(r"(Receiving objects|Resolving deltas):\s+(\d+)%")
RECEIVED = 0.8
RESCUED = "rescued"
LEFTOVERS = ("*.lock", "reftable/*.lock", "reftable/tmp_*", "objects/pack/tmp_*", "objects/pack/*.lock", "objects/pack/*.keep", "objects/info/*.lock")


@dataclass(frozen=True)
class Remote:
    default: str = ""
    heads: dict[str, str] = field(default_factory=dict)
    tags: dict[str, tuple[str, str]] = field(default_factory=dict)


@dataclass(frozen=True)
class Saved:
    ref: str
    kind: str
    name: str
    commit: str
    at: int
    reason: str


@dataclass(frozen=True)
class Commit:
    id: str
    at: int
    author: str
    subject: str


def share_of(text: str) -> float | None:
    found = SHARE.findall(text)
    if not found:
        return None
    phase, percent = found[-1]
    done = int(percent) / 100
    return done * RECEIVED if phase.startswith("Receiving") else RECEIVED + done * (1 - RECEIVED)


def stamp_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def moment_of(stamp: str) -> int:
    return int(datetime.strptime(stamp, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=timezone.utc).timestamp() * 1000)


def look(commands: Commands, address: str) -> Remote:
    said = commands.git(Path(os.devnull), "ls-remote", "--symref", address, "HEAD", "refs/heads/*", "refs/tags/*", seconds=LOOK_SECONDS).decode("utf-8", "replace")
    default, heads, tags, peeled = "", {}, {}, {}
    for line in said.splitlines():
        value, _, ref = line.partition("\t")
        if value.startswith("ref: refs/heads/") and ref == "HEAD":
            default = value.removeprefix("ref: refs/heads/")
        elif ref.startswith("refs/heads/"):
            heads[ref.removeprefix("refs/heads/")] = value
        elif ref.startswith("refs/tags/") and ref.endswith("^{}"):
            peeled[ref.removeprefix("refs/tags/").removesuffix("^{}")] = value
        elif ref.startswith("refs/tags/"):
            tags[ref.removeprefix("refs/tags/")] = value
    return Remote(default if default in heads else "", heads, {name: (value, peeled.get(name, value)) for name, value in tags.items()})


class Copy:
    def __init__(self, commands: Commands, folder: Path):
        self.commands = commands
        self.folder = Path(folder)
        self.place = self.folder / "code.git"
        self.known: dict[str, str] | None = None
        self.main = ""

    def git(self, verb: str, *args: str, **options) -> bytes:
        return self.commands.git(self.place, verb, *args, **options)

    @property
    def exists(self) -> bool:
        return (self.place / "HEAD").is_file() and (self.place / "config").is_file()

    def prepare(self, description: str) -> None:
        self.place.mkdir(parents=True, exist_ok=True)
        if not self.exists:
            self.git("init", "--bare", "--quiet", "--ref-format=reftable", "--template=", "--initial-branch=main")
        wanted = {self.place / "info" / "attributes": ATTRIBUTES, self.place / "description": description + "\n"}
        for path, text in wanted.items():
            path.parent.mkdir(exist_ok=True)
            if not path.is_file() or path.read_text(encoding="utf-8") != text:
                path.write_text(text, encoding="utf-8")
        for pattern in LEFTOVERS:
            for left in self.place.glob(pattern):
                os.chmod(left, 0o600)
                left.unlink(missing_ok=True)

    def refs(self, under: str = "refs/") -> dict[str, str]:
        if self.known is None:
            lines = [line.split(" ", 2) for line in self.git("for-each-ref", "--format=%(HEAD) %(objectname) %(refname)").decode("utf-8", "replace").replace("  ", "- ").splitlines()]
            self.known = {ref: value for _, value, ref in lines}
            self.main = next((ref.removeprefix("refs/heads/") for mark, _, ref in lines if mark == "*"), "")
        return {ref: value for ref, value in self.known.items() if ref.startswith(under)}

    def current(self, kind: str) -> dict[str, str]:
        base = f"refs/{kind}/"
        return {ref.removeprefix(base): value for ref, value in self.refs(base).items()}

    def kept(self) -> list[Saved]:
        found = []
        for ref, value in self.refs("refs/kept/").items():
            if parts := KEPT.fullmatch(ref):
                kind, name, stamp, reason = parts.groups()
                found.append(Saved(ref, kind, name, value, moment_of(stamp), reason))
        return found

    def present(self, objects: list[str]) -> set[str]:
        if not objects:
            return set()
        said = self.git("cat-file", "--batch-check=%(objectname) %(objecttype)", stdin="\n".join(objects) + "\n").decode("ascii", "replace")
        return {line.split()[0] for line in said.splitlines() if not line.endswith("missing")}

    def change(self, lines: list[str]) -> None:
        if not lines:
            return
        known = dict(self.refs())
        self.known = None
        self.git("update-ref", "--stdin", stdin="".join(f"{line}\n" for line in ["start", *lines, "prepare", "commit"]))
        for verb, ref, *values in (line.split(" ") for line in lines):
            if verb == "delete":
                known.pop(ref, None)
            else:
                known[ref] = values[0]
        self.known = known

    def forget_incoming(self) -> None:
        self.change([f"delete {ref}" for ref in self.refs("refs/incoming/")])

    def fetch(self, address: str, kind: str, names: list[str], source: str = "", tell: Callable[[float], None] | None = None) -> None:
        source = source or kind
        told = ""

        def hear(text: str) -> None:
            nonlocal told
            told = (told + text)[-400:]
            if tell and (share := share_of(told)) is not None:
                tell(share)

        self.known = None
        specs = "".join(f"+refs/{source}/{name}:refs/incoming/{kind}/{name}\n" for name in names)
        self.git("fetch", "--stdin", "--force", "--no-tags", "--no-write-fetch-head", "--no-recurse-submodules", "--no-auto-maintenance", "--progress", address, stdin=specs, seconds=FETCH_SECONDS, told=hear)

    def goes_on(self, old: str, new: str) -> bool:
        return self.commands.holds(self.place, "merge-base", "--is-ancestor", old, new)

    def settle(self, kind: str, wanted: set[str], on_github: set[str]) -> None:
        now, incoming, stamp = self.current(kind), self.refs(f"refs/incoming/{kind}/"), stamp_now()
        fresh = {ref.removeprefix(f"refs/incoming/{kind}/"): value for ref, value in incoming.items()}
        leaving, arriving = [], []
        for name, old in now.items():
            new = fresh.get(name)
            if new == old or (new is None and name in wanted):
                continue
            if new is None:
                reason = "left" if name in on_github else "deleted"
                leaving += [f"create refs/kept/{kind}/{name}/{stamp}-{reason} {old}", f"delete refs/{kind}/{name} {old}"]
            else:
                if kind == "tags" or not self.goes_on(old, new):
                    arriving.append(f"create refs/kept/{kind}/{name}/{stamp}-replaced {old}")
                arriving.append(f"update refs/{kind}/{name} {new} {old}")
        arriving += [f"create refs/{kind}/{name} {value}" for name, value in fresh.items() if name not in now]
        self.change(leaving)
        self.change([*arriving, *(f"delete {ref}" for ref in incoming)])

    def bring(self, address: str, wanted: Callable[[Remote], set[str]], every_tag: bool, tell: Callable[[float], None] | None = None) -> Remote:
        for attempt in range(3):
            remote = look(self.commands, address)
            names = wanted(remote) & set(remote.heads)
            try:
                self.forget_incoming()
                self.bring_heads(address, remote, names, tell)
                self.bring_tags(address, remote, every_tag)
                break
            except Trouble as trouble:
                if trouble.code != "ref_changed" or attempt == 2:
                    raise
        self.refs()
        if remote.default in names and remote.default != self.main:
            self.git("symbolic-ref", "HEAD", f"refs/heads/{remote.default}")
            self.main = remote.default
        return remote

    def bring_heads(self, address: str, remote: Remote, names: set[str], tell: Callable[[float], None] | None) -> None:
        now = self.current("heads")
        missing = sorted(name for name in names if now.get(name) != remote.heads[name])
        if missing:
            self.fetch(address, "heads", missing, tell=tell)
        self.settle("heads", names, set(remote.heads))

    def bring_tags(self, address: str, remote: Remote, every_tag: bool) -> None:
        now = self.current("tags")
        if not now and not remote.tags:
            return
        here = self.present(sorted({peeled for _, peeled in remote.tags.values()}))
        names = {name for name, (_, peeled) in remote.tags.items() if every_tag or name in now or peeled in here}
        missing = sorted(name for name in names if now.get(name) != remote.tags[name][0])
        if missing:
            self.fetch(address, "tags", missing)
        self.settle("tags", names, set(remote.tags))

    def bring_wiki(self, address: str) -> bool:
        try:
            remote = look(self.commands, address)
        except Trouble as trouble:
            if trouble.code in ("not_found", "forbidden"):
                return False
            raise
        now = self.current("wiki")
        missing = sorted(name for name, value in remote.heads.items() if now.get(name) != value)
        self.forget_incoming()
        if missing:
            self.fetch(address, "wiki", missing, source="heads")
        self.settle("wiki", set(remote.heads), set(remote.heads))
        return bool(remote.heads)

    def commits(self, ids: list[str]) -> dict[str, Commit]:
        if not ids:
            return {}
        said = self.git("log", "--no-walk=unsorted", "--stdin", "--encoding=UTF-8", "--format=%H%x1f%ct%x1f%an%x1f%s%x1e", stdin="\n".join(ids) + "\n").decode("utf-8", "replace")
        parts = (entry.strip("\n").split("\x1f") for entry in said.split("\x1e") if entry.strip("\n"))
        return {part[0]: Commit(part[0], int(part[1]) * 1000, part[2], part[3]) for part in parts if len(part) == 4}

    def unusual(self, commit: str) -> tuple[int, bool]:
        entries = self.git("ls-tree", "-r", "-z", commit).split(b"\0")
        rules = [entry.split()[2].decode() for entry in entries if entry.endswith((b"\t.gitattributes", b"/.gitattributes"))]
        large = bool(rules) and b"filter=lfs" in self.git("cat-file", "--batch", stdin="".join(f"{rule}\n" for rule in rules))
        return sum(entry.startswith(b"160000 ") for entry in entries), large

    def packs(self) -> list[Path]:
        return sorted((self.place / "objects" / "pack").glob("*.pack"))

    def size(self) -> int:
        total = 0
        for folder, _, names in os.walk(self.folder):
            for name in names:
                try:
                    total += os.stat(os.path.join(folder, name)).st_size
                except OSError:
                    continue
        return total

    def tidy(self) -> None:
        if len(self.packs()) > MANY_PACKS:
            self.git("repack", "-d", "--geometric=2", "--quiet", seconds=CHECK_SECONDS)

    def check(self) -> None:
        for pack in self.packs():
            index = pack.with_suffix(".idx")
            if not index.is_file():
                raise Trouble("damaged", "a pack has no index")
            try:
                self.git("verify-pack", str(index), seconds=CHECK_SECONDS)
            except Trouble as trouble:
                if not pack.is_file():
                    continue
                raise Trouble("damaged", trouble.detail) if trouble.code not in ("offline", "disk_full") else trouble
        self.git("rev-list", "--objects", "--all", "--quiet", seconds=CHECK_SECONDS)

    def drop_kept(self, before: int) -> list[Saved]:
        old = [saved for saved in self.kept() if saved.at < before]
        if old:
            self.change([f"delete {saved.ref} {saved.commit}" for saved in old])
            self.git("repack", "-a", "-d", "--quiet", seconds=CHECK_SECONDS)
        return old

    def set_aside(self) -> None:
        if self.place.exists():
            self.known = None
            os.replace(self.place, self.folder / f"code.damaged-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.git")

    def to_rescue(self) -> list[Path]:
        return sorted(aside for aside in self.folder.glob("code.damaged-*.git") if not (aside / RESCUED).exists())

    def rescue(self) -> int:
        saved = 0
        for aside in self.to_rescue():
            saved += self.rescue_from(aside)
            (aside / RESCUED).touch()
        return saved

    def rescue_from(self, aside: Path) -> int:
        try:
            said = self.commands.git(aside, "for-each-ref", "--format=%(objectname) %(refname)").decode("utf-8", "replace")
        except Trouble:
            return 0
        have, stamp, saved = self.refs(), stamp_now(), 0
        shared = self.commands.git(aside, "cat-file", "--batch-check=%(objectname) %(objecttype)", stdin="".join(f"{value}\n" for value in set(have.values()))).decode("ascii", "replace")
        known = "".join(f"^{line.split()[0]}\n" for line in shared.splitlines() if line.endswith((" commit", " tag")))
        for value, _, ref in (line.partition(" ") for line in said.splitlines()):
            if ref.startswith("refs/kept/"):
                target = ref
            elif ref.startswith(("refs/heads/", "refs/tags/", "refs/wiki/")) and have.get(ref) != value:
                target = f"refs/kept/{ref.removeprefix('refs/')}/{stamp}-replaced"
            else:
                continue
            try:
                pack = self.commands.git(aside, "pack-objects", "--revs", "--stdout", "--quiet", stdin=f"{value}\n{known}", seconds=CHECK_SECONDS)
                self.git("index-pack", "--stdin", stdin=pack, seconds=CHECK_SECONDS)
                self.change([f"create {target} {value}"])
                saved += 1
            except Trouble:
                continue
        return saved

    def remove(self) -> None:
        def let_go(action, path, _):
            os.chmod(path, 0o700)
            action(path)

        if self.folder.exists():
            shutil.rmtree(self.folder, onexc=let_go)
