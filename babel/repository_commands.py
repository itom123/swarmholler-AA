from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

LOCAL = frozenset((
    "archive", "bundle", "cat-file", "for-each-ref", "grep", "index-pack", "init", "log", "ls-tree",
    "merge-base", "pack-objects", "repack", "rev-list", "symbolic-ref", "update-ref", "verify-pack",
))
REMOTE = frozenset(("fetch", "ls-remote"))
OWN_LOGIN = "BABEL_GITHUB_TOKEN"
SHARED_LOGIN = "SWARMHOLLER_GH_TOKEN"
KEPT_ENVIRONMENT = ("SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "PATH", "TEMP", "TMP", "LOCALAPPDATA", "PROGRAMDATA", "NUMBER_OF_PROCESSORS", "HOME", "LANG")
PLAIN_SECONDS = 600
GH_SECONDS = 60
PROGRAMS = {
    "git": (r"C:\Program Files\Git\cmd\git.exe", r"D:\Program Files\Git\cmd\git.exe"),
    "gh": (r"C:\Program Files\GitHub CLI\gh.exe",),
}
TROUBLE = (
    ("disk_full", re.compile(r"no space left|not enough space|disk quota|out of disk", re.I)),
    ("rate_limited", re.compile(r"rate limit|HTTP 429|error: 429|abuse detection", re.I)),
    ("signed_out", re.compile(r"bad credentials|HTTP 401|error: 401|authentication failed|could not read (username|password)|invalid username or", re.I)),
    ("not_found", re.compile(r"repository .*not found|HTTP 404|HTTP 410|error: 404|does not appear to be a git repository", re.I)),
    ("forbidden", re.compile(r"HTTP 403|error: 403|HTTP 451|error: 451|access denied|repository .*disabled", re.I)),
    ("ref_changed", re.compile(r"couldn't find remote ref", re.I)),
    ("damaged", re.compile(
        r"corrupt|bad object|missing (blob|tree|commit|tag)|missing object|unable to read|loose object|sha1 mismatch|pack.*(invalid|mismatch|not a|bad)|does not match index|"
        r"not a valid object|failed to traverse|inflate|broken link|not a git repository|invalid sha1 pointer", re.I)),
    ("offline", re.compile(
        r"could not resolve|couldn't resolve|timed out|timeout|connection|network|unreachable|early eof|hung up|HTTP 5\d\d|error: 5\d\d|"
        r"error connecting|no such host|tls|ssl|schannel|unexpected disconnect|too slow", re.I)),
)
EVERYWHERE = frozenset(("disk_full", "rate_limited", "signed_out", "offline", "no_disk"))


class Trouble(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class Answer:
    status: int
    headers: dict[str, str]
    body: Any


def trouble_in(text: str, otherwise: str = "failed") -> Trouble:
    code = next((name for name, pattern in TROUBLE if pattern.search(text)), otherwise)
    lines = [line.strip() for line in re.split(r"[\r\n]+", text) if line.strip()]
    said = next((line for line in lines if line.startswith(("fatal:", "error:", "gh:"))), lines[-1] if lines else "")
    return Trouble(code, said[:300])


def program(name: str) -> str | None:
    found = shutil.which(name) or next((place for place in PROGRAMS[name] if Path(place).is_file()), None)
    if found and name == "git" and os.name == "nt":
        direct = Path(found).resolve().parent.parent / "mingw64" / "bin" / "git.exe"
        return str(direct) if direct.is_file() else found
    return found


def helper_folders(git: str) -> list[str]:
    home = Path(git).parent
    folders = [home, home.parent.parent / "usr" / "bin"]
    return [str(folder) for folder in folders if os.name == "nt" and home.name == "bin" and folder.is_dir()]


def login() -> str:
    for name in (OWN_LOGIN, SHARED_LOGIN):
        if token := os.environ.get(name, "").strip():
            return token
    if sys.platform == "win32":
        import winreg
        with contextlib.suppress(OSError), winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            for name in (OWN_LOGIN, SHARED_LOGIN):
                with contextlib.suppress(OSError):
                    if token := str(winreg.QueryValueEx(key, name)[0]).strip():
                        return token
    return ""


def end_tree(child: subprocess.Popen) -> None:
    if child.poll() is not None:
        return
    if os.name == "nt":
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(child.pid)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20, creationflags=hidden())
    with contextlib.suppress(OSError):
        child.kill()


def hidden() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)


class Commands:
    def __init__(self, work: Path, git: list[str] | None = None, gh: list[str] | None = None, token: Callable[[], str] = login, protocols: str = "https"):
        self.work = Path(work)
        self.git_program = git or [program("git") or "git"]
        self.gh_program = gh or [program("gh") or "gh"]
        self.token = token
        self.protocols = protocols
        self.left: int | None = None

    def address(self, owner: str, name: str) -> str:
        return f"https://github.com/{owner}/{name}.git"

    def environment(self, signed_in: bool = False) -> dict[str, str]:
        environment = {name: value for name, value in os.environ.items() if name.upper() in KEPT_ENVIRONMENT}
        path = next((name for name in environment if name.upper() == "PATH"), "PATH")
        environment[path] = os.pathsep.join([*helper_folders(self.git_program[0]), environment.get(path, "")])
        environment.update(
            GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0", GIT_LITERAL_PATHSPECS="1", GIT_ALLOW_PROTOCOL=self.protocols, GIT_OPTIONAL_LOCKS="0",
            GIT_NO_REPLACE_OBJECTS="1", GCM_INTERACTIVE="never", GH_CONFIG_DIR=str(self.work), GH_HOST="github.com", GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1", NO_COLOR="1",
        )
        if signed_in:
            token = self.token()
            if not token:
                raise Trouble("signed_out", "no GitHub login is set")
            environment["GH_TOKEN"] = token
        return environment

    def git_line(self, place: Path, verb: str, args: Iterable[str]) -> list[str]:
        if verb not in LOCAL and verb not in REMOTE:
            raise PermissionError(f"git {verb} is not a command of the backup")
        settings = ["core.hooksPath=" + os.devnull, "core.longpaths=true", "core.quotePath=false", "core.autocrlf=false", "gc.auto=0", "maintenance.auto=false", "pack.threads=2", "index.threads=2", "grep.threads=4", "advice.graftFileDeprecated=false"]
        if verb in REMOTE:
            helper = " ".join('"%s"' % Path(part).as_posix() for part in self.gh_program)
            settings += [
                "credential.helper=", f"credential.helper=!{helper} auth git-credential", "fetch.unpackLimit=1", "fetch.writeCommitGraph=false", "fetch.parallel=1",
                "submodule.recurse=false", "http.lowSpeedLimit=1000", "http.lowSpeedTime=60", "http.followRedirects=initial", "protocol.version=2",
            ]
        return [*self.git_program, *(part for setting in settings for part in ("-c", setting)), f"--git-dir={place}", verb, *args]

    def git(
        self, place: Path, verb: str, *args: str, stdin: str | bytes | None = None, seconds: float = PLAIN_SECONDS, ok: tuple[int, ...] = (0,),
        told: Callable[[str], None] | None = None,
    ) -> bytes:
        line = self.git_line(place, verb, args)
        code, said, complaint = self.run(line, self.environment(verb in REMOTE), stdin, seconds, told)
        if code not in ok:
            raise trouble_in(complaint or f"git {verb} ended with {code}")
        return said

    def holds(self, place: Path, *args: str) -> bool:
        code, _, complaint = self.run(self.git_line(place, args[0], args[1:]), self.environment(), None, PLAIN_SECONDS, None)
        if code not in (0, 1):
            raise trouble_in(complaint or f"git {args[0]} ended with {code}")
        return code == 0

    def open_git(self, place: Path, verb: str, *args: str) -> subprocess.Popen:
        if verb not in LOCAL:
            raise PermissionError(f"git {verb} is not a local command")
        self.work.mkdir(parents=True, exist_ok=True)
        return subprocess.Popen(
            self.git_line(place, verb, args), env=self.environment(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=hidden(), cwd=self.work)

    def run(self, line: list[str], environment: dict[str, str], stdin: str | bytes | None, seconds: float, told: Callable[[str], None] | None, target: Path | None = None) -> tuple[int, bytes, str]:
        self.work.mkdir(parents=True, exist_ok=True)
        data = stdin.encode("utf-8") if isinstance(stdin, str) else stdin
        with target.open("wb") if target else contextlib.nullcontext(subprocess.PIPE) as out:
            child = subprocess.Popen(
                line, env=environment, cwd=self.work, stdin=subprocess.DEVNULL if data is None else subprocess.PIPE, stdout=out, stderr=subprocess.PIPE, creationflags=hidden())
            said: list[bytes] = []
            complaint: list[bytes] = []

            def write() -> None:
                with contextlib.suppress(OSError):
                    child.stdin.write(data)
                with contextlib.suppress(OSError):
                    child.stdin.close()

            def listen() -> None:
                while block := child.stderr.read1(8192):
                    complaint.append(block)
                    if told:
                        with contextlib.suppress(Exception):
                            told(block.decode("utf-8", "replace"))

            tasks = [threading.Thread(target=listen, daemon=True)]
            if child.stdout:
                tasks.append(threading.Thread(target=lambda: said.append(child.stdout.read()), daemon=True))
            if data is not None:
                tasks.append(threading.Thread(target=write, daemon=True))
            for task in tasks:
                task.start()
            try:
                code = child.wait(seconds)
            except subprocess.TimeoutExpired:
                end_tree(child)
                raise Trouble("offline", f"no answer in {seconds:.0f} seconds") from None
            finally:
                end_tree(child)
                for task in tasks:
                    task.join(20)
                for stream in (child.stdout, child.stderr):
                    if stream:
                        stream.close()
        return code, b"".join(said), b"".join(complaint).decode("utf-8", "replace")

    def read(self, path: str, etag: str = "") -> Answer:
        if not re.fullmatch(r"[A-Za-z0-9][\w.-]*(/[\w.-]+)*(\?[\w.=&:%+-]*)?", path) or ".." in path:
            raise PermissionError("this address is not one of the backup")
        condition = ["-H", f"If-None-Match: {etag}"] if etag else []
        return self.ask(["-i", "--method", "GET", *condition, path])

    def query(self, text: str, **values: str | int | None) -> Any:
        if not re.match(r"\s*query\b", text) or re.search(r"\bmutation\b", text):
            raise PermissionError("only queries are allowed")
        given = [part for name, value in values.items() if value is not None for part in ("-F" if isinstance(value, int) else "-f", f"{name}={value}")]
        answer = self.ask(["-i", "graphql", "-f", f"query={text}", *given])
        problems = answer.body.get("errors") if isinstance(answer.body, dict) else None
        if problems or not isinstance(answer.body, dict) or not answer.body.get("data"):
            raise trouble_in(json.dumps(problems)[:500], "offline")
        return answer.body["data"]

    def ask(self, args: list[str]) -> Answer:
        started = time.monotonic()
        code, said, complaint = self.run([*self.gh_program, "api", *args], self.environment(True), None, GH_SECONDS, None)
        head, _, body = said.replace(b"\r\n", b"\n").partition(b"\n\n")
        lines = head.decode("utf-8", "replace").split("\n")
        shown = re.match(r"HTTP/[\d.]+ (\d{3})", lines[0])
        if not shown:
            raise trouble_in(complaint or f"gh ended with {code} after {time.monotonic() - started:.0f} seconds", "offline")
        status = int(shown.group(1))
        headers = {name.strip().lower(): value.strip() for name, _, value in (line.partition(":") for line in lines[1:])}
        if headers.get("x-ratelimit-resource") == "core" and headers.get("x-ratelimit-remaining", "").isdigit():
            self.left = int(headers["x-ratelimit-remaining"])
        if status in (403, 429) and (headers.get("x-ratelimit-remaining") == "0" or "retry-after" in headers or b"rate limit" in body.lower()):
            raise Trouble("rate_limited", headers.get("x-ratelimit-reset", ""))
        if status >= 400:
            raise trouble_in(f"gh: HTTP {status}")
        if status == 304 or not body.strip():
            return Answer(status, headers, None)
        try:
            return Answer(status, headers, json.loads(body))
        except ValueError:
            raise Trouble("offline", "the answer of GitHub is not complete") from None

    def pages(self, path: str) -> Iterable[Any]:
        joint = "&" if "?" in path else "?"
        number = 1
        while True:
            answer = self.read(f"{path}{joint}per_page=100&page={number}")
            yield from answer.body or []
            if len(answer.body or []) < 100:
                return
            number += 1

    def save(self, path: str, target: Path, seconds: float) -> None:
        if not re.fullmatch(r"repos/[\w.-]+/[\w.-]+/releases/assets/\d+", path):
            raise PermissionError("this address is not a release file")
        code, _, complaint = self.run([*self.gh_program, "api", "--method", "GET", "-H", "Accept: application/octet-stream", path], self.environment(True), None, seconds, None, target)
        if code:
            raise trouble_in(complaint or f"gh ended with {code}", "offline")
