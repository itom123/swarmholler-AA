#!/usr/bin/env python3
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
REPO_SLUG = "itom123/swarmholler-AA"
ORIGIN_URL = "https://github.com/%s.git" % REPO_SLUG
GITHUB_LOGIN = "itom123"
LIVE_BRANCH = "review-implementation-20261221"
MAIN_BRANCH = "main"
CHECK_NAME = "ci"
LIVE_ARTIFACTS = ("index.html", "babel/frontend/dist-live/index.html")

STATE_DIR = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "SwarmhollerAutoSync"
STATE_PATH = STATE_DIR / "state.json"
LOCK_PATH = STATE_DIR / "sync.lock"
LOG_PATH = STATE_DIR / "sync.log"

QUIET_SECONDS = 60
MAX_CHANGED_FILES = 300
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024
LOG_ROTATE_BYTES = 512 * 1024
PROMOTE_DEPTH = 20
ALERT_AFTER = 3
CI_OVERDUE_SECONDS = 3600
TOKEN_NAME = "SWARMHOLLER_GH_TOKEN"


class Pause(Exception):
    pass


class Review(Pause):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def find_exe(name: str, candidates: list[str]) -> str:
    found = shutil.which(name)
    if found:
        return str(Path(found))
    for candidate in candidates:
        if Path(candidate).is_file():
            return candidate
    raise RuntimeError("%s executable not found" % name)


GIT = find_exe("git", [
    r"C:\Program Files\Git\cmd\git.exe",
    r"D:\Program Files\Git\cmd\git.exe",
])
GH = find_exe("gh", [r"C:\Program Files\GitHub CLI\gh.exe"])

BASE_ENV = {k: v for k, v in os.environ.items() if not k.upper().startswith(("GIT_", "GH_", "GITHUB_", TOKEN_NAME))}
BASE_ENV.update(
    GIT_TERMINAL_PROMPT="0",
    GH_PROMPT_DISABLED="1",
    GH_HOST="github.com",
    GIT_LITERAL_PATHSPECS="1",
    PYTHONIOENCODING="utf-8",
)


def login_env() -> dict[str, str]:
    token = os.environ.get(TOKEN_NAME) or ""
    if not token and sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                token = str(winreg.QueryValueEx(key, TOKEN_NAME)[0])
        except OSError:
            pass
    return {"GH_TOKEN": token} if token else {}


def run(
    args: list[str], extra_env: dict[str, str] | None = None, timeout: int = 120, ok: tuple[int, ...] = (0,),
) -> subprocess.CompletedProcess:
    env = {**BASE_ENV, **login_env()}
    if extra_env:
        env.update(extra_env)
    proc = subprocess.run(
        args, cwd=str(ROOT), env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode not in ok:
        err = proc.stderr.decode("utf-8", "replace").strip()
        out = proc.stdout.decode("utf-8", "replace").strip()
        detail = (err or out or "exit %d" % proc.returncode).splitlines()[-1][:300]
        verb = Path(args[0]).stem
        sub = next((a for a in args[1:] if a in (
            "fetch", "push", "commit", "add", "status", "diff", "ls-remote",
            "rev-parse", "write-tree", "cat-file", "update-ref", "merge-tree", "commit-tree", "merge", "api",
        )), "run")
        raise RuntimeError("%s %s failed (exit %d): %s" % (verb, sub, proc.returncode, detail))
    return proc


def git_command(*args: str) -> list[str]:
    credential = 'credential.helper=!"%s" auth git-credential' % Path(GH).as_posix()
    return [
        GIT, "-c", "core.hooksPath=NUL", "-c", "credential.helper=", "-c", credential,
        "-c", "push.followTags=false", *args,
    ]


def git(*args: str, extra_env: dict[str, str] | None = None, timeout: int = 120) -> str:
    return run(git_command(*args), extra_env=extra_env, timeout=timeout).stdout.decode("utf-8", "replace").rstrip("\n")


def gh(*args: str, timeout: int = 30) -> str:
    return run([GH, *args], timeout=timeout).stdout.decode("utf-8", "replace").strip()


def rotate_log() -> None:
    try:
        if LOG_PATH.exists() and LOG_PATH.stat().st_size > LOG_ROTATE_BYTES:
            backup = LOG_PATH.with_name(LOG_PATH.name + ".1")
            if backup.exists():
                backup.unlink()
            LOG_PATH.replace(backup)
    except OSError:
        pass


def log(message: str) -> None:
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        rotate_log()
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write("%s %s\n" % (utc_now(), message))
    except OSError:
        pass


def read_state() -> dict[str, Any]:
    try:
        value = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(state: dict[str, Any]) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".new")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(STATE_PATH)


def acquire_lock():
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    fh = LOCK_PATH.open("a+b")
    try:
        fh.seek(0)
        import msvcrt
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        fh.close()
        return None
    return fh


def is_ancestor(older: str, newer: str) -> bool:
    proc = subprocess.run(
        [GIT, "merge-base", "--is-ancestor", older, newer], cwd=str(ROOT), env=BASE_ENV,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode not in (0, 1):
        raise RuntimeError("merge-base --is-ancestor failed (%d)" % proc.returncode)
    return proc.returncode == 0


def live_hashes() -> dict[str, Any]:
    out: dict[str, Any] = {}
    for rel in LIVE_ARTIFACTS:
        path = ROOT / rel
        if path.is_file():
            data = path.read_bytes()
            out[rel] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    return out


def check_identity() -> None:
    if not (ROOT / ".git").is_dir():
        raise Pause("not a git checkout")
    push_urls = git("remote", "get-url", "--push", "--all", "origin").splitlines()
    fetch_urls = git("remote", "get-url", "--all", "origin").splitlines()
    if push_urls != [ORIGIN_URL] or fetch_urls != [ORIGIN_URL]:
        raise Pause("unexpected origin URL")
    branch = git("symbolic-ref", "--quiet", "--short", "HEAD")
    if branch != LIVE_BRANCH:
        raise Pause("not on live branch (on %s)" % branch)
    for marker in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-apply", "rebase-merge", "sequencer", "BISECT_START", "AUTO_MERGE"):
        if (ROOT / ".git" / marker).exists():
            raise Pause("git operation active (%s)" % marker)
    if (ROOT / ".git" / "index.lock").exists():
        raise Pause("index.lock present")
    login = gh("api", "user", "--jq", ".login")
    if login != GITHUB_LOGIN:
        raise Pause("GitHub account mismatch (%s)" % (login or "unknown"))


FORBIDDEN_DIRS = {
    ".git", ".venv", ".venv-bundle", "node_modules", "__pycache__", "connectors",
    "downloads", "downloads-test", "logs", "aa-index", "data",
}
FORBIDDEN_TOP = {"file"}
FORBIDDEN_NAMES = {
    ".env", "secrets.env", "zlib_live.json", "zlib_live.db", "swarmholler-jobs.db",
    "aa_sync.log", "aa_sync.err.log",
}
FORBIDDEN_SUFFIXES = (
    ".db", ".db-shm", ".db-wal", ".db.lock", ".sqlite", ".sqlite3", ".log",
    ".pem", ".key", ".pfx", ".p12", ".torrent", ".part",
)
FORBIDDEN_PREFIXES = ("recovery_", "incognito-")
SCRATCH_SUFFIXES = ("_tmp.json", ".tmp.json")
BOOK_STORES = {"vault", "vaults", "books"}
BOOK_SUFFIXES = (
    ".epub", ".kepub", ".pdf", ".mobi", ".azw", ".azw1", ".azw3", ".azw4", ".kfx", ".kpf", ".prc", ".pdb",
    ".lit", ".lrf", ".fb2", ".fbz", ".djvu", ".djv", ".chm", ".cbz", ".cbr", ".cb7", ".cbt",
    ".doc", ".docx", ".odt", ".rtf", ".m4b", ".aax",
    ".zip", ".rar", ".7z", ".tar", ".tgz", ".gz", ".bz2", ".xz", ".zst",
)
TOP_FILES = {"index.html", "requirements.txt"}
LOOSE_SUFFIXES = (".txt", ".html", ".htm", ".csv", ".xml", ".png", ".jpg", ".jpeg", ".webp", ".gif")
MEDIA_SIGNATURES = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF8", b"\x00\x00\x01\x00", b"wOFF", b"wOF2")


def forbidden_reason(rel: str) -> str | None:
    p = rel.replace("\\", "/")
    lower = p.lower()
    parts = lower.split("/")
    name = parts[-1]
    if lower in FORBIDDEN_TOP or parts[0] in FORBIDDEN_TOP:
        return "local-only artefact"
    if parts[0].startswith(FORBIDDEN_PREFIXES):
        return "local-only or handover material"
    if any(part in FORBIDDEN_DIRS for part in parts[:-1]):
        return "runtime/dependency directory"
    if lower.endswith(".claude/settings.local.json") or lower.startswith(".claude/worktrees/"):
        return "local agent settings"
    if name in FORBIDDEN_NAMES or name.endswith(".env"):
        return "environment/secret file"
    if name.endswith(SCRATCH_SUFFIXES) or (name.startswith(".") and name.endswith(".json")):
        return "temporary scratch data"
    if name.endswith(FORBIDDEN_SUFFIXES) or ".db-" in name:
        return "database/log/key file"
    if len(parts) == 1 and name.endswith(LOOSE_SUFFIXES) and name not in TOP_FILES:
        return "loose page, note or picture in the main folder"
    if parts[0] in BOOK_STORES and len(parts) > 1:
        return "book folder"
    if name.endswith(BOOK_SUFFIXES):
        return "book or archive file"
    if parts[0] == "live-ui" and len(parts) > 1 and parts[1] in ("dist-proto", "releases"):
        return "prototype/rollback backup"
    return None


def content_reason(blob: bytes) -> str | None:
    head = blob[:4096].removeprefix(b"\xef\xbb\xbf").lstrip()
    if head.startswith((b"%PDF-", b"{\\rtf")) or (head.startswith(b"<?xml") and b"<FictionBook" in head):
        return "book content"
    if b"\0" not in blob or blob.startswith(MEDIA_SIGNATURES):
        return None
    if blob[:4] == b"RIFF" and blob[8:12] == b"WEBP":
        return None
    return "binary content that is not an image or font"


SECRET_PATTERNS = [
    ("private-key", re.compile(rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("github-token", re.compile(rb"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("github-pat", re.compile(rb"github_pat_[A-Za-z0-9_]{20,}")),
    ("sk-token", re.compile(rb"sk-[A-Za-z0-9_-]{20,}")),
    ("aws-access-key", re.compile(rb"AKIA[0-9A-Z]{16}")),
    ("slack-token", re.compile(rb"xox[baprs]-[A-Za-z0-9-]{10,}")),
    ("tablet-key", re.compile(rb"\bbt_[A-Za-z0-9_-]{43}")),
    ("bearer-token", re.compile(rb"(?i)authorization\s*:\s*bearer\s+[A-Za-z0-9._~+/-]{16,}")),
]
GENERATED_BUNDLES = set(LIVE_ARTIFACTS)


def secret_env_values() -> list[tuple[str, bytes]]:
    values: list[tuple[str, bytes]] = []
    for rel in ("babel/secrets.env", "babel/.env"):
        path = ROOT / rel
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if len(value) >= 8 and re.search(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD)$", key, re.I) and not value.startswith(("<", "$")):
                values.append((key, value.encode("utf-8")))
    return values


def secret_rule(diff: str) -> str | None:
    if "Binary files " in diff or "\x00" in diff:
        return None
    added = [line.encode("utf-8") for line in diff.splitlines() if line.startswith("+") and not line.startswith("+++")]
    for rule, pattern in SECRET_PATTERNS:
        if any(pattern.search(line) for line in added):
            return rule
    return None


def diff_flag(*args: str, extra_env: dict[str, str] | None = None) -> str:
    return run([GIT, *args], extra_env=extra_env).stdout.decode("utf-8", "replace")


def staged_reason(rel: str, extra_env: dict[str, str], env_values: list[tuple[str, bytes]]) -> str | None:
    if any(ch in rel for ch in ("\r", "\n")):
        return "suspicious path name"
    reason = forbidden_reason(rel)
    if reason:
        return reason
    size = int(run([GIT, "cat-file", "-s", ":" + rel], extra_env=extra_env).stdout.decode().strip())
    if size > MAX_FILE_BYTES:
        return "larger than %d MiB" % (MAX_FILE_BYTES // 1024 ** 2)
    blob = run([GIT, "show", ":" + rel], extra_env=extra_env).stdout
    reason = content_reason(blob)
    if reason:
        return reason
    for key, value in env_values:
        if value in blob:
            return "value of %s" % key
    if rel in GENERATED_BUNDLES:
        return None
    rule = secret_rule(diff_flag(
        "diff", "--cached", "--unified=0", "--no-color", "--no-ext-diff", "--no-renames", "--", rel, extra_env=extra_env))
    return "possible " + rule if rule else None


def staged_names(extra_env: dict[str, str], *flags: str) -> list[str]:
    raw = run([GIT, "diff", "--cached", "--name-only", "-z", "--no-renames", *flags], extra_env=extra_env).stdout
    return [n for n in raw.decode("utf-8", "replace").split("\0") if n]


def scan_index(extra_env: dict[str, str]) -> list[str]:
    present = staged_names(extra_env, "--diff-filter=d")
    env_values = secret_env_values()
    refused = {rel: reason for rel in present if (reason := staged_reason(rel, extra_env, env_values))}
    added = set(staged_names(extra_env, "--diff-filter=A"))
    tracked = ["%s (%s)" % item for item in refused.items() if item[0] not in added]
    if tracked:
        raise Review("refused change to a tracked file: " + "; ".join(tracked[:6]))
    if refused:
        git("update-index", "--force-remove", "--", *refused, extra_env=extra_env)
    total = sum(
        int(run([GIT, "cat-file", "-s", ":" + rel], extra_env=extra_env).stdout.decode().strip())
        for rel in present if rel not in refused
    )
    if total > MAX_TOTAL_BYTES:
        raise Review("staged total %d bytes exceeds limit %d" % (total, MAX_TOTAL_BYTES))
    return ["%s (%s)" % item for item in refused.items()]


def scan_worktree() -> tuple[str, list[str], list[str]] | None:
    entries = [e for e in git("status", "--porcelain=v1", "-z", "-uall", "--no-renames").split("\0") if e]
    if not entries:
        return None
    if len(entries) > MAX_CHANGED_FILES:
        raise Review("%d working-tree changes exceeds per-run limit %d" % (len(entries), MAX_CHANGED_FILES))
    td = tempfile.mkdtemp(prefix="index-", dir=STATE_DIR)
    try:
        idx = Path(td) / "index"
        shutil.copy2(ROOT / ".git" / "index", idx)
        extra_env = {"GIT_INDEX_FILE": str(idx)}
        git("add", "-A", extra_env=extra_env)
        refused = scan_index(extra_env)
        return git("write-tree", extra_env=extra_env).strip(), staged_names(extra_env), refused
    finally:
        shutil.rmtree(td, ignore_errors=True)


def checkpoint(refused: list[str]) -> str | None:
    first = scan_worktree()
    if first is None:
        return None
    refused += first[2]
    if not first[1]:
        return None
    head = git("rev-parse", "HEAD").strip()
    time.sleep(QUIET_SECONDS)
    second = scan_worktree()
    if second is None or second[0] != first[0] or git("rev-parse", "HEAD").strip() != head:
        raise Pause("Files are still being edited (%d changed)" % len((second or first)[1]))
    tree = second[0]
    git("read-tree", tree)
    git("commit", "-q", "-m", "Auto-sync live workspace %s" % datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
    if git("rev-parse", "HEAD^").strip() != head or git("rev-parse", "HEAD^{tree}").strip() != tree:
        raise RuntimeError("commit readback mismatch")
    return git("rev-parse", "HEAD").strip()


def ci_state(sha: str) -> str:
    raw = gh("api", "repos/%s/commits/%s/check-runs?check_name=%s&per_page=50" % (REPO_SLUG, sha, CHECK_NAME))
    runs = [r for r in json.loads(raw)["check_runs"] if r["app"]["slug"] == "github-actions"]
    if any(r["conclusion"] == "success" for r in runs):
        return "success"
    if not runs or any(r["status"] != "completed" for r in runs):
        return "pending"
    return "failure"


def ci_overdue(sha: str) -> bool:
    return time.time() - int(git("show", "-s", "--format=%ct", sha)) > CI_OVERDUE_SECONDS


def remote_tip(branch: str) -> str:
    return git("rev-parse", "--verify", "refs/remotes/origin/%s" % branch).strip()


def fetch() -> None:
    git("fetch", "--no-tags", "--no-recurse-submodules", "--atomic", "origin",
        *["+refs/heads/%s:refs/remotes/origin/%s" % (b, b) for b in (MAIN_BRANCH, LIVE_BRANCH)])


def integrate_main() -> str | None:
    head = git("rev-parse", "HEAD").strip()
    main = remote_tip(MAIN_BRANCH)
    if is_ancestor(main, head):
        return None
    status = ci_state(main)
    if status == "failure":
        raise Review("CI failed on main %s; not merged into live" % main[:7])
    if status != "success":
        raise (Review if ci_overdue(main) else Pause)("main %s has no CI result yet; not merged into live" % main[:7])
    target = main
    if not is_ancestor(head, main):
        merged = run(git_command("merge-tree", "--write-tree", "--name-only", "--no-messages", head, main), ok=(0, 1))
        lines = merged.stdout.decode("utf-8", "replace").splitlines()
        if merged.returncode:
            raise Review("main %s conflicts with live edits in %s" % (main[:7], ", ".join(lines[1:6])))
        target = git("commit-tree", lines[0], "-p", head, "-p", main, "-m", "Merge main %s into live workspace" % main[:7]).strip()
    try:
        git("merge", "--ff-only", "-q", target)
    except RuntimeError as exc:
        if git("rev-parse", "HEAD").strip() != head:
            raise
        raise Pause("main %s waits for uncommitted live edits: %s" % (main[:7], exc))
    if git("rev-parse", "HEAD").strip() != target:
        raise RuntimeError("merge readback mismatch")
    return main


def push_live() -> tuple[bool, str | None]:
    head = git("rev-parse", "HEAD").strip()
    remote = remote_tip(LIVE_BRANCH)
    if remote == head:
        return False, None
    backup = None
    if not is_ancestor(remote, head):
        backup = "refs/heads/autosync-backup/%s-%s" % (LIVE_BRANCH, datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
        git("push", "--no-follow-tags", "origin", "%s:%s" % (remote, backup))
    git("push", "--no-follow-tags", "--force-with-lease=refs/heads/%s:%s" % (LIVE_BRANCH, remote),
        "origin", "%s:refs/heads/%s" % (head, LIVE_BRANCH))
    if git("ls-remote", "origin", "refs/heads/%s" % LIVE_BRANCH).split()[0] != head:
        raise RuntimeError("remote readback mismatch for %s" % LIVE_BRANCH)
    return True, backup


def promote() -> str | None:
    head = git("rev-parse", "HEAD").strip()
    main = remote_tip(MAIN_BRANCH)
    if main == head or not is_ancestor(main, head):
        return None
    commits = git("rev-list", "--first-parent", "--max-count=%d" % PROMOTE_DEPTH, "%s..%s" % (main, head)).split()
    for sha in commits:
        if not is_ancestor(main, sha):
            continue
        status = ci_state(sha)
        if status == "success":
            git("push", "--no-follow-tags", "origin", "%s:refs/heads/%s" % (sha, MAIN_BRANCH))
            if git("ls-remote", "origin", "refs/heads/%s" % MAIN_BRANCH).split()[0] != sha:
                raise RuntimeError("remote readback mismatch for %s" % MAIN_BRANCH)
            return sha
        if status == "failure" and sha == head:
            raise Review("CI failed on live commit %s; main stays at %s" % (sha[:7], main[:7]))
    if commits and ci_overdue(commits[-1]):
        raise Review("no CI result for live commits since %s in over %d minutes" % (commits[-1][:7], CI_OVERDUE_SECONDS // 60))
    return None


def align_local_main() -> None:
    main = remote_tip(MAIN_BRANCH)
    try:
        old = git("rev-parse", "--verify", "refs/heads/%s" % MAIN_BRANCH).strip()
    except RuntimeError:
        return
    if old != main and is_ancestor(old, main):
        git("update-ref", "refs/heads/%s" % MAIN_BRANCH, main, old)


def alert(key: str, text: str) -> None:
    folder = STATE_DIR / "notices"
    path = folder / (hashlib.sha256(key.encode("utf-8")).hexdigest()[:16] + ".json")
    try:
        folder.mkdir(parents=True, exist_ok=True)
        staged = path.with_suffix(".new")
        staged.write_text(json.dumps({"text": text, "createdUTC": utc_now()}, ensure_ascii=False), encoding="utf-8")
        os.replace(staged, path)
    except OSError as exc:
        log("ERROR: a notice was not saved: %s" % exc)


def count_problems(before: Any, problems: list[str]) -> tuple[dict[str, int], list[str]]:
    old = before if isinstance(before, dict) else {}
    counts = {problem: int(old.get(problem) or 0) + 1 for problem in problems}
    return counts, [problem for problem, count in counts.items() if count == ALERT_AFTER]


def sync(state: dict[str, Any]) -> tuple[str, list[str]]:
    check_identity()
    done: list[str] = []
    waiting: list[str] = []
    problems: list[str] = []

    def step(action) -> Any:
        try:
            return action()
        except Review as exc:
            problems.append(str(exc))
        except Pause as exc:
            waiting.append(str(exc))
        return None

    refused: list[str] = []
    committed = step(lambda: checkpoint(refused))
    problems += ["left out, move or delete it: " + item for item in refused]
    if committed:
        done.append("Committed %s" % committed[:7])
    fetch()
    merged = step(integrate_main)
    if merged:
        done.append("Merged main %s into live" % merged[:7])
    pushed, backup = push_live()
    if pushed:
        done.append("Pushed live %s" % git("rev-parse", "HEAD").strip()[:7])
    if backup:
        done.append("Remote-only commits preserved at %s" % backup)
    promoted = step(promote)
    if promoted:
        done.append("Promoted %s to main" % promoted[:7])
        fetch()
    align_local_main()
    if remote_tip(MAIN_BRANCH) != git("rev-parse", "HEAD").strip() and not problems and not waiting:
        waiting.append("live is ahead of main until CI passes")
    parts = done + ["WAITING: " + w for w in waiting] + ["REVIEW: " + p for p in problems]
    return "; ".join(parts) or "Current", problems


def check_range(base: str, head: str) -> int:
    names = [n for n in git("diff", "--name-only", "-z", "--no-renames", "--diff-filter=d", "%s...%s" % (base, head)).split("\0") if n]
    problems = ["%s: %s" % (rel, reason) for rel in names if (reason := forbidden_reason(rel))]
    for rel in names:
        reason = content_reason(run([GIT, "show", "%s:%s" % (head, rel)]).stdout)
        if reason:
            problems.append("%s: %s" % (rel, reason))
        if rel in GENERATED_BUNDLES:
            continue
        diff = git("diff", "--unified=0", "--no-color", "--no-ext-diff", "--no-renames", "%s...%s" % (base, head), "--", rel)
        rule = secret_rule(diff)
        if rule:
            problems.append("%s: possible %s" % (rel, rule))
    for problem in problems:
        print(problem)
    print("checked %d files, %d problems" % (len(names), len(problems)))
    return 1 if problems else 0


def check_login() -> int:
    try:
        missing = [name for name in ("node", "npm") if not shutil.which(name)]
        if missing:
            raise RuntimeError("not found: " + ", ".join(missing))
        if not login_env():
            raise RuntimeError(TOKEN_NAME + " is not set")
        account = gh("api", "user", "--jq", ".login")
        if account != GITHUB_LOGIN:
            raise RuntimeError("wrong GitHub account")
        git("push", "--dry-run", "origin", "HEAD:refs/heads/login-check")
        result = "Login check: passed"
    except Exception as exc:
        result = "Login check: FAILED: %s" % str(exc)[:300]
    log(result)
    print(result)
    return int("FAILED" in result)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Two-way Swarmholler workspace sync gated by CI")
    parser.add_argument("--status", action="store_true", help="print the last state and exit")
    parser.add_argument("--check-login", action="store_true", help="installer: test the GitHub login that works without a signed-in user")
    parser.add_argument("--check-range", nargs=2, metavar=("BASE", "HEAD"), help="scan a commit range for forbidden files, books and secrets")
    args = parser.parse_args(argv)
    if args.status:
        print(json.dumps(read_state(), indent=2, ensure_ascii=False))
        return 0
    if args.check_login:
        return check_login()
    if args.check_range:
        return check_range(*args.check_range)
    lock = acquire_lock()
    if lock is None:
        print("sync already running")
        return 0
    state = read_state()
    problems: list[str] = []
    code = 0
    try:
        result, problems = sync(state)
    except Pause as exc:
        result = "PAUSED: " + str(exc)
        problems = [str(exc)]
    except Exception as exc:
        result = "ERROR: %s: %s" % (type(exc).__name__, str(exc)[:300])
        problems = [result]
        code = 1
    finally:
        try:
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        lock.close()
    counts, due = count_problems(state.get("problemCounts"), problems)
    new_state: dict[str, Any] = {
        "checkedUTC": utc_now(), "result": result, "problems": problems,
        "problemRuns": max(counts.values(), default=0), "problemCounts": counts,
    }
    try:
        new_state.update(
            localBranch=git("symbolic-ref", "--quiet", "--short", "HEAD"),
            head=git("rev-parse", "HEAD").strip(),
            main=remote_tip(MAIN_BRANCH),
            live=live_hashes(),
        )
    except Exception:
        pass
    write_state(new_state)
    log(result)
    print(result)
    if due:
        digest = hashlib.sha256(due[0].encode("utf-8")).hexdigest()[:10]
        alert("swarmholler-sync-%s-%s" % (utc_now()[:10], digest), "Swarmholler sync needs attention\n" + "\n".join(due))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
