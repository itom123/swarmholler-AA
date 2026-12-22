#!/usr/bin/env python3
"""Local-authority auto-sync: checkpoint the live workspace and mirror it to GitHub.

Local files are the single source of truth. The script never pulls, merges,
rebuilds or deploys. It commits stable working-tree edits after a quiet
interval, pushes them to origin/main and origin/review-implementation-20261221,
and if the remote has commits the local checkout does not, it first saves the
remote tip under refs/heads/autosync-backup/* and then replaces it with the
local tree using --force-with-lease.

State, lock and log live outside the repository:
  %LOCALAPPDATA%\\SwarmhollerAutoSync\\state.json
  %LOCALAPPDATA%\\SwarmhollerAutoSync\\sync.lock
  %LOCALAPPDATA%\\SwarmhollerAutoSync\\sync.log
"""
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
AUTHORITY_BRANCH = "review-implementation-20261221"
MIRROR_BRANCHES = ("main", AUTHORITY_BRANCH)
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


class Pause(Exception):
    """Expected hold: the workspace is not ready to sync this cycle."""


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

BASE_ENV = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GH_", "GITHUB_"))}
BASE_ENV.update(
    GIT_TERMINAL_PROMPT="0",
    GH_PROMPT_DISABLED="1",
    GH_HOST="github.com",
    GIT_LITERAL_PATHSPECS="1",
    PYTHONIOENCODING="utf-8",
)


def run(args: list[str], extra_env: dict[str, str] | None = None, timeout: int = 120) -> subprocess.CompletedProcess:
    env = dict(BASE_ENV)
    if extra_env:
        env.update(extra_env)
    proc = subprocess.run(
        args, cwd=str(ROOT), env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", "replace").strip()
        out = proc.stdout.decode("utf-8", "replace").strip()
        detail = (err or out or "exit %d" % proc.returncode).splitlines()[-1][:300]
        verb = Path(args[0]).stem
        sub = next((a for a in args[1:] if a in (
            "fetch", "push", "commit", "add", "status", "diff", "ls-remote",
            "rev-parse", "read-tree", "write-tree", "cat-file", "update-ref", "api",
        )), "run")
        raise RuntimeError("%s %s failed (exit %d): %s" % (verb, sub, proc.returncode, detail))
    return proc


def git(*args: str, extra_env: dict[str, str] | None = None, timeout: int = 120) -> str:
    credential = 'credential.helper=!"%s" auth git-credential' % Path(GH).as_posix()
    cmd = [
        GIT, "-c", "core.hooksPath=NUL", "-c", "credential.helper=", "-c", credential,
        "-c", "push.followTags=false", *args,
    ]
    return run(cmd, extra_env=extra_env, timeout=timeout).stdout.decode("utf-8", "replace").rstrip("\n")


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
    if branch != AUTHORITY_BRANCH:
        raise Pause("not on authority branch (on %s)" % branch)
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
    if name in FORBIDDEN_NAMES or name.endswith(".env"):
        return "environment/secret file"
    if name.endswith(FORBIDDEN_SUFFIXES) or ".db-" in name:
        return "database/log/key file"
    if parts[0] == "live-ui" and len(parts) > 1 and parts[1] in ("dist-proto", "releases"):
        return "prototype/rollback backup"
    return None


SECRET_PATTERNS = [
    ("private-key", re.compile(rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("github-token", re.compile(rb"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("github-pat", re.compile(rb"github_pat_[A-Za-z0-9_]{20,}")),
    ("sk-token", re.compile(rb"sk-[A-Za-z0-9_-]{20,}")),
    ("aws-access-key", re.compile(rb"AKIA[0-9A-Z]{16}")),
    ("slack-token", re.compile(rb"xox[baprs]-[A-Za-z0-9-]{10,}")),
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


def diff_flag(*args: str, extra_env: dict[str, str] | None = None) -> str:
    return run([GIT, *args], extra_env=extra_env).stdout.decode("utf-8", "replace")


def scan_staged(names: list[str], extra_env: dict[str, str]) -> None:
    env_values = secret_env_values()
    for rel in names:
        if any(ch in rel for ch in ("\r", "\n")):
            raise Pause("Review: suspicious path name")
        blob = run([GIT, "show", ":" + rel], extra_env=extra_env).stdout
        for key, value in env_values:
            # Search every staged version, including generated bundles.
            if value in blob:
                raise Pause("Review: value of %s appears in staged %s" % (key, rel))
        if rel in GENERATED_BUNDLES:
            continue
        diff = diff_flag("diff", "--cached", "--unified=0", "--no-color", "--no-ext-diff", "--no-renames", "--", rel, extra_env=extra_env)
        if "Binary files " in diff or "\x00" in diff:
            continue
        added = [line.encode("utf-8") for line in diff.splitlines() if line.startswith("+") and not line.startswith("+++")]
        for rule, pattern in SECRET_PATTERNS:
            for line in added:
                if pattern.search(line):
                    raise Pause("Review: possible %s in staged %s" % (rule, rel))


def build_candidate_tree(state_dir: str = str(STATE_DIR)):
    """Stage the whole worktree into a copy of the real index; return (tree, names, env, tempdir).

    Starting from a copy of .git/index (not a fresh read-tree) keeps the stat
    cache identical to what a real `git add -A` will see, so the approved tree
    and the tree committed later cannot disagree over racily-clean entries.
    """
    td = tempfile.mkdtemp(prefix="index-", dir=state_dir)
    idx = Path(td) / "index"
    shutil.copy2(ROOT / ".git" / "index", idx)
    extra_env = {"GIT_INDEX_FILE": str(idx)}
    try:
        git("add", "-A", extra_env=extra_env)
        tree = git("write-tree", extra_env=extra_env).strip()
        raw = run([GIT, "diff", "--cached", "--name-only", "-z", "--no-renames"], extra_env=extra_env).stdout
        names = [n for n in raw.decode("utf-8", "replace").split("\0") if n]
        return tree, names, extra_env, td
    except Exception:
        shutil.rmtree(td, ignore_errors=True)
        raise


def validate_candidate(names: list[str], extra_env: dict[str, str]) -> None:
    if not names:
        raise Pause("no staged changes")
    if len(names) > MAX_CHANGED_FILES:
        raise Pause("Review: %d changed files exceeds per-run limit %d" % (len(names), MAX_CHANGED_FILES))
    bad = []
    for rel in names:
        reason = forbidden_reason(rel)
        if reason:
            bad.append("%s (%s)" % (rel, reason))
    if bad:
        raise Pause("Review: forbidden paths in changes: " + ", ".join(bad[:6]) + (" ..." if len(bad) > 6 else ""))
    # Deleted paths are real changes (counted and path-checked above) but have no staged content:
    # `git cat-file :path` fails for them, which used to stop every run after the first deletion.
    deleted_raw = run([GIT, "diff", "--cached", "--name-only", "-z", "--no-renames", "--diff-filter=D"], extra_env=extra_env).stdout
    deleted = {n for n in deleted_raw.decode("utf-8", "replace").split("\0") if n}
    present = [rel for rel in names if rel not in deleted]
    total = 0
    for rel in present:
        size = int(run([GIT, "cat-file", "-s", ":" + rel], extra_env=extra_env).stdout.decode().strip())
        if size > MAX_FILE_BYTES:
            raise Pause("Review: %s is %d bytes (limit %d)" % (rel, size, MAX_FILE_BYTES))
        total += size
    if total > MAX_TOTAL_BYTES:
        raise Pause("Review: staged total %d bytes exceeds limit %d" % (total, MAX_TOTAL_BYTES))
    scan_staged(present, extra_env)


def checkpoint_if_stable(state: dict[str, Any]) -> str | None:
    """Commit local edits once two scans >= QUIET_SECONDS apart agree. Returns short sha or None."""
    status_raw = git("status", "--porcelain=v1", "-z", "-uall", "--no-renames")
    entries = [e for e in status_raw.split("\0") if e]
    if not entries:
        state.pop("pending", None)
        return None
    if len(entries) > MAX_CHANGED_FILES:
        raise Pause("Review: %d working-tree changes exceeds per-run limit %d" % (len(entries), MAX_CHANGED_FILES))
    head = git("rev-parse", "HEAD").strip()
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tree, names, extra_env, td = build_candidate_tree()
    try:
        validate_candidate(names, extra_env)
    finally:
        shutil.rmtree(td, ignore_errors=True)
    now = time.time()
    pending = state.get("pending") if isinstance(state.get("pending"), dict) else None
    if pending and pending.get("tree") == tree and pending.get("head") == head:
        since = float(pending.get("since", now))
        if now - since < QUIET_SECONDS:
            state["pending"] = {**pending, "last_seen": now}
            raise Pause("Waiting for quiet interval (%ds of %ds)" % (int(now - since), QUIET_SECONDS))
    else:
        state["pending"] = {"tree": tree, "head": head, "since": now, "count": len(names), "files": names[:40]}
        raise Pause("Waiting for unchanged second scan (%d files)" % len(names))

    # Stable and approved: stage for real, confirm the tree is identical, then commit.
    git("add", "-A")
    real_tree = git("write-tree").strip()
    if real_tree != tree:
        git("reset", "-q")
        state.pop("pending", None)
        raise Pause("Files changed during commit; retry next cycle")
    message = "Auto-sync live workspace %s" % datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    git("commit", "-q", "-m", message)
    new_head = git("rev-parse", "HEAD").strip()
    parent = git("rev-parse", "HEAD^").strip()
    if parent != head or git("rev-parse", "HEAD^{tree}").strip() != tree:
        raise RuntimeError("commit readback mismatch")
    state.pop("pending", None)
    return new_head[:7]


def sync_branches(head: str) -> tuple[list[str], list[str]]:
    pushed: list[str] = []
    backups: list[str] = []
    git("fetch", "--no-tags", "--no-recurse-submodules", "--atomic", "origin",
        *["refs/heads/%s:refs/remotes/origin/%s" % (b, b) for b in MIRROR_BRANCHES])
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for target in MIRROR_BRANCHES:
        remote_ref = "refs/remotes/origin/%s" % target
        remote_sha = git("rev-parse", "--verify", remote_ref).strip()
        if remote_sha == head:
            continue
        if not is_ancestor(remote_sha, head):
            # Remote has commits the local authority does not. Preserve them under a backup ref.
            backup_name = "autosync-backup/%s-%s" % (target, stamp)
            git("push", "--no-follow-tags", "--recurse-submodules=no", "origin",
                "%s:refs/heads/%s" % (remote_sha, backup_name))
            backups.append("refs/heads/" + backup_name)
        # Fast-forward when possible; otherwise local wins via lease-protected replacement.
        git("push", "--no-follow-tags", "--recurse-submodules=no",
            "--force-with-lease=refs/heads/%s:%s" % (target, remote_sha),
            "origin", "%s:refs/heads/%s" % (head, target))
        remote_after = git("ls-remote", "origin", "refs/heads/%s" % target).split()[0]
        if remote_after != head:
            raise RuntimeError("remote readback mismatch for %s" % target)
        pushed.append(target)
    return pushed, backups


def align_local_main(head: str) -> None:
    try:
        old = git("rev-parse", "--verify", "refs/heads/main").strip()
    except RuntimeError:
        return
    if old != head and is_ancestor(old, head):
        git("update-ref", "refs/heads/main", head, old)


def sync(state: dict[str, Any]) -> str:
    check_identity()
    checkpointed = checkpoint_if_stable(state)
    head = git("rev-parse", "HEAD").strip()
    pushed, backups = sync_branches(head)
    align_local_main(head)
    parts = []
    if checkpointed:
        parts.append("Checkpointed " + checkpointed)
    if pushed:
        parts.append("Pushed %s to %s" % (head[:7], ", ".join(pushed)))
    if backups:
        parts.append("Remote-only commits preserved at " + ", ".join(backups))
    if not parts:
        parts.append("Current")
    state["result"] = "; ".join(parts)
    state["head"] = head
    state["pushed"] = pushed
    state["backups"] = backups
    state["live"] = live_hashes()
    return state["result"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Local-authority Swarmholler workspace sync")
    parser.add_argument("--status", action="store_true", help="print the last state and exit")
    args = parser.parse_args(argv)
    if args.status:
        print(json.dumps(read_state(), indent=2, ensure_ascii=False))
        return 0
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    lock = acquire_lock()
    if lock is None:
        print("sync already running")
        return 0
    state = read_state()
    code = 0
    try:
        result = sync(state)
    except Pause as exc:
        result = "PAUSED: " + str(exc)
    except Exception as exc:  # keep the task result diagnostic without dumping a traceback into the log
        result = "ERROR: %s: %s" % (type(exc).__name__, str(exc)[:300])
        code = 1
    finally:
        try:
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        lock.close()
    state["checkedUTC"] = utc_now()
    try:
        state["localBranch"] = git("symbolic-ref", "--quiet", "--short", "HEAD")
        state["head"] = git("rev-parse", "HEAD").strip()
        state["live"] = live_hashes()
    except Exception:
        pass
    state["result"] = result
    write_state(state)
    log(result)
    print(result)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
