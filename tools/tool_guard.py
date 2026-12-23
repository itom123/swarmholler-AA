#!/usr/bin/env python3
from __future__ import annotations

import ast
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import auto_sync as base
import launch_service as launcher

HOME = Path(__file__).resolve().parent.parent
INSTALLER_FILES = ("ops/windows/install-go-live.ps1", "ops/windows/start-with-windows.ps1", "tools/tool_guard.py")
GUARD_FILES = ("tool_guard.py", "auto_sync.py", "launch_service.py")
RUN_SECONDS = 50 * 60
CHECK_SECONDS = 5 * 60
TRIAL_STARTS = 3
ERRORS_BEFORE_SWITCH = 5
RETRY_SECONDS = 600
LAUNCHER_PROOF_SECONDS = 25 * 60
ISSUE_RETRY_SECONDS = 24 * 3600


def parts(folder: Path) -> list[str]:
    found: set[str] = set()
    waiting = ["go_live"]
    while waiting:
        name = waiting.pop()
        path = folder / (name + ".py")
        if name in found or not path.is_file():
            continue
        found.add(name)
        for node in ast.walk(ast.parse(path.read_bytes())):
            if isinstance(node, ast.Import):
                waiting += [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                waiting.append(node.module.split(".")[0])
    return sorted(name + ".py" for name in found)


def digest(folder: Path, names: list[str] | tuple[str, ...]) -> str:
    value = hashlib.sha256()
    for name in names:
        path = folder / name
        value.update(name.encode() + b"\0" + hashlib.sha256(path.read_bytes() if path.is_file() else b"").digest())
    return value.hexdigest()[:16]


def installer_id(folder: Path) -> str:
    return digest(folder, INSTALLER_FILES)


class Guard:
    def __init__(self, home: Path) -> None:
        self.home = home
        self.config = launcher.read_json(home / "config.json")
        self.live = Path(self.config["live"])
        self.tool = launcher.read_json(home / "tool.json")
        base.ROOT = self.live

    @property
    def current(self) -> dict[str, str]:
        return self.tool.get("current") or self.installed

    @property
    def installed(self) -> dict[str, str]:
        return {"id": "", "commit": str(self.config.get("toolCommit") or "")}

    def folder(self, version: dict[str, str]) -> Path:
        return self.home / "versions" / version["id"] / "tools" if version["id"] else self.home / "tools"

    def fallback(self) -> dict[str, str] | None:
        previous = self.tool.get("previous")
        if previous and (self.folder(previous) / "go_live.py").is_file():
            return previous
        return self.installed if self.current["id"] else None

    def save(self) -> None:
        if launcher.read_json(self.home / "config.json").get("toolCommit") == self.config.get("toolCommit"):
            launcher.write_json(self.home / "tool.json", self.tool)

    def say(self, text: str) -> None:
        if text == self.tool.get("result"):
            return
        self.tool["result"] = text
        with (self.home / "go-live.log").open("a", encoding="utf-8") as stream:
            stream.write("%s TOOL: %s\n" % (base.utc_now(), text))

    def start(self, version: dict[str, str], *arguments: str) -> bool | None:
        since = base.utc_now()
        command = [sys.executable, "-I", "-B", str(self.folder(version) / "go_live.py"), "--live", str(self.live), "--home", str(self.home), *arguments]
        try:
            code = subprocess.run(
                command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=CHECK_SECONDS if arguments else RUN_SECONDS, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ).returncode
        except (OSError, subprocess.SubprocessError):
            return False
        if code:
            return False
        checked = str(launcher.read_json(self.home / "state.json").get("checkedUTC") or "")
        return True if arguments or checked >= since else None

    def at_fault(self, version: dict[str, str], other: dict[str, str], *arguments: str) -> bool:
        return bool(self.start(other, *arguments)) and not self.start(version, *arguments)

    def refuse(self, refused_id: str, commit: str, name: str) -> None:
        self.tool["refused"] = [*(self.tool.get("refused") or []), refused_id][-50:]
        self.say("The %s from %s does not work here. The one before it stays in use" % (name, commit[:7]))
        base.alert("swarmholler-tool-" + refused_id, "Swarmholler go-live\nThe new %s did not work. The previous one stays in use, and the fixing agent gets an issue." % name)
        lock = launcher.hold_lock(self.home / "go-live.lock")
        if lock is None:
            return
        with lock:
            path = self.home / "state.json"
            state = launcher.read_json(path)
            state.setdefault("issue", {
                "title": "The new %s does not work" % name,
                "body": "\n".join((
                    "The workstation refused the %s from `%s`, although CI passed on it. The one before it stays in use." % (name, commit),
                    "", "`tools/tool_guard.py` first starts a new version for a check, then for one real run. The older version worked at the same time, so the PC is not the cause.",
                    "", "The error text stays on the workstation, because this repository is public.",
                    "", "Find what stops this version on a Windows workstation while CI passes. Correct the cause and add a test. If the code is not the cause, change nothing and say so.",
                )),
                "until": time.time() + ISSUE_RETRY_SECONDS,
            })
            launcher.write_json(path, state)

    def propose(self) -> None:
        state = launcher.read_json(self.home / "state.json")
        commit = str(launcher.read_json(self.home / "pin.json").get("commit") or "")
        if self.tool.get("trial") or state.get("mode") != "on" or not commit or state.get("verified") != commit:
            return
        if time.time() < float(self.tool.get("proposeAfter") or 0):
            return
        source, current = self.home / "releases" / commit / "tools", self.current
        names = parts(source)
        version = {"id": digest(source, names), "commit": commit}
        in_use = self.folder(current)
        if version["id"] == digest(in_use, parts(in_use)) or version["id"] in (self.tool.get("refused") or []):
            return
        if commit == current["commit"] or not base.is_ancestor(current["commit"], commit):
            return
        target = self.folder(version)
        shutil.rmtree(target, ignore_errors=True)
        target.mkdir(parents=True)
        for name in names:
            shutil.copyfile(source / name, target / name)
        if not self.start(version, "--dry-run"):
            if self.at_fault(version, current, "--dry-run"):
                self.refuse(version["id"], commit, "go-live tool")
            else:
                self.tool["proposeAfter"] = time.time() + RETRY_SECONDS
            return
        self.tool.update(current=version, previous=current, trial=True, starts=0, errors=0)

    def run(self) -> None:
        version, trial = self.current, bool(self.tool.get("trial"))
        if trial:
            self.tool["starts"] = int(self.tool.get("starts") or 0) + 1
            self.save()
            if self.tool["starts"] > TRIAL_STARTS:
                self.go_back(version)
                self.start(self.current)
                return
        good = self.start(version)
        if good:
            self.tool["errors"] = 0
            if trial:
                self.accept(version)
            return
        if good is None:
            return
        self.tool["errors"] = int(self.tool.get("errors") or 0) + 1
        if self.tool["errors"] < (1 if trial else ERRORS_BEFORE_SWITCH):
            return
        self.tool.update(errors=0, starts=0)
        other = self.fallback()
        if other and self.at_fault(version, other):
            self.go_back(version)

    def accept(self, version: dict[str, str]) -> None:
        self.tool["trial"] = False
        self.say("The go-live tool from %s is in use" % version["commit"][:7])
        kept = {version["id"], str((self.tool.get("previous") or {}).get("id") or "")}
        for path in (self.home / "versions").iterdir():
            if path.name not in kept:
                shutil.rmtree(path, ignore_errors=True)

    def go_back(self, version: dict[str, str]) -> None:
        self.tool.update(current=self.fallback(), previous=None, trial=False, starts=0, errors=0)
        self.refuse(version["id"], version["commit"], "go-live tool")

    def launcher_works(self, script: Path) -> bool:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            home = Path(folder)
            release = home / "releases" / "check"
            for name in launcher.BABEL_DATA:
                (home / "live" / name).parent.mkdir(parents=True, exist_ok=True)
                (home / "live" / name).touch()
            (release / "babel").mkdir(parents=True)
            (release / "babel" / "reading_room_sync.py").write_text("print('started')\n", encoding="utf-8")
            launcher.write_json(release / launcher.MARKER, {"commit": "check"})
            launcher.write_json(home / "pin.json", {"commit": "check"})
            launcher.write_json(home / "config.json", {"live": str(home / "live")})
            (home / "tools").mkdir()
            shutil.copyfile(script, home / "tools" / "launch_service.py")
            try:
                code = subprocess.run(
                    [sys.executable, "-I", "-B", str(home / "tools" / "launch_service.py"), "reading-room"], timeout=60,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                ).returncode
            except (OSError, subprocess.SubprocessError):
                return False
            return code == 0 and launcher.read_json(home / "runs" / "reading-room.json").get("exit") == 0

    def replace_launcher(self, source: Path) -> None:
        target = self.home / "tools" / "launch_service.py"
        staged = target.with_name(target.name + ".new")
        shutil.copyfile(source, staged)
        os.replace(staged, target)

    def update_launcher(self) -> None:
        target, before = self.home / "tools" / "launch_service.py", self.home / "tools" / "launch_service.previous"
        trial = self.tool.get("launcher")
        if trial:
            records = [launcher.read_json(launcher.run_path(self.home, name)) for name in launcher.ENTRIES]
            if any(float(record.get("started") or 0) > trial["since"] for record in records):
                self.tool["launcher"] = None
                self.say("The service launcher from %s is in use" % trial["commit"][:7])
            elif time.time() > trial["since"] + LAUNCHER_PROOF_SECONDS:
                self.replace_launcher(before)
                self.tool["launcher"] = None
                self.refuse(trial["id"], trial["commit"], "service launcher")
            return
        version = self.current
        if self.tool.get("trial") or not version["id"]:
            return
        source = self.folder(version) / "launch_service.py"
        new = "launcher-" + digest(source.parent, [source.name])
        if source.read_bytes() == target.read_bytes() or new in (self.tool.get("refused") or []):
            return
        if not self.launcher_works(source):
            if self.launcher_works(target):
                self.refuse(new, version["commit"], "service launcher")
            return
        shutil.copyfile(target, before)
        self.tool["launcher"] = {"id": new, "commit": version["commit"], "since": time.time()}
        self.save()
        self.replace_launcher(source)

    def tell_installer(self) -> None:
        commit = str(launcher.read_json(self.home / "pin.json").get("commit") or "")
        new = installer_id(self.home / "releases" / commit)
        if new in (self.config.get("installer"), self.tool.get("installerTold")) or not base.is_ancestor(self.installed["commit"], commit):
            return
        base.alert("swarmholler-installer", "Swarmholler go-live\nThe installer changed. Run ops\\windows\\install-go-live.ps1 once as administrator. Until then, everything continues as before.")
        self.tool["installerTold"] = new


def main() -> int:
    lock = launcher.hold_lock(HOME / "tool-guard.lock")
    if lock is None:
        return 0
    with lock:
        guard = Guard(HOME)
        for step in (guard.propose, guard.run, guard.update_launcher, guard.tell_installer):
            try:
                step()
            except Exception as exc:
                guard.say("ERROR in %s: %s: %s" % (step.__name__, type(exc).__name__, str(exc)[:300]))
            guard.save()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
