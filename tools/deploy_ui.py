#!/usr/bin/env python3
"""Gate, deploy, or roll back the live UI page.

    python tools/deploy_ui.py            deploy live-ui/dist-live/index.html over <repo>/index.html
    python tools/deploy_ui.py --check    run the gate only; change nothing
    python tools/deploy_ui.py --rollback restore the newest saved release from live-ui/releases/

Deploy is four steps, in this order:
  1. gate:   the build must carry data-build="live", /api/jobs and swarmholler.client, and
             must not contain prototype markers (Sample record, Contributor A, checksum-00,
             Prototype controls);
  2. backup: the current root page is saved as live-ui/releases/index.<UTC time>.html
             (the newest 10 are kept);
  3. swap:   the build is written to <repo>/index.html.new, flushed to disk, and os.replace()d
             over <repo>/index.html in one move, so the server never reads a half-written page;
  4. record: old and new SHA-256 are printed and one row is appended to docs/ui-deployments.md.

Never roll back with `git checkout`, `git stash` or `git restore`: HEAD holds an obsolete page.
The server reads index.html from disk on every request; no restart is needed or performed here.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "live-ui" / "dist-live" / "index.html"
TARGET = ROOT / "index.html"
RELEASES = ROOT / "live-ui" / "releases"
LOG = ROOT / "docs" / "ui-deployments.md"

KEEP_RELEASES = 10
REPLACE_ATTEMPTS = 20
REPLACE_DELAY_S = 0.05

# The live build must carry all of these.
REQUIRED_MARKERS = ("/api/jobs", "swarmholler.client")
# The prototype build (and the old demo page) carries at least one of these.
FORBIDDEN_MARKERS = ("Sample record", "Contributor A", "checksum-00", "Prototype controls")
# data-build="%MODE%" in live-ui/index.html becomes data-build="live" only in the live build.
LIVE_HTML_TAG = re.compile(r'<html\b[^>]*\bdata-build="live"')

RELEASE_GLOB = "index.*.html"
LOG_HEADER = (
    "# UI deployments\n\n"
    "| UTC time | Action | SHA-256 before | SHA-256 after | Release backup |\n"
    "|---|---|---|---|---|\n"
)


class GateError(RuntimeError):
    """The candidate page is not a live build; nothing was changed."""


class DeployError(RuntimeError):
    """A step after the gate failed; the message says what state the files are in."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(Path(path).read_bytes())


def gate_failures(data: bytes) -> list[str]:
    """Return every reason the bytes are not a deployable live page (empty list = pass)."""
    text = data.decode("utf-8", errors="replace")
    problems: list[str] = []
    head = text[:4096]
    if not LIVE_HTML_TAG.search(head):
        problems.append('missing data-build="live" on the <html> element')
    for marker in REQUIRED_MARKERS:
        if marker not in text:
            problems.append(f"missing required marker: {marker}")
    for marker in FORBIDDEN_MARKERS:
        if marker in text:
            problems.append(f"contains prototype marker: {marker}")
    return problems


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _release_path(releases: Path, now: datetime) -> Path:
    """A new, unused release filename; microsecond UTC stamp keeps names in time order."""
    stamp = now
    while True:
        candidate = releases / ("index." + stamp.strftime("%Y%m%dT%H%M%S.%fZ") + ".html")
        if not candidate.exists():
            return candidate
        # Same microsecond twice: step forward so name order still equals time order.
        stamp += timedelta(microseconds=1)


def _releases(releases: Path) -> list[Path]:
    if not releases.is_dir():
        return []
    return sorted(p for p in releases.glob(RELEASE_GLOB) if p.is_file())


def _fsync_write(path: Path, data: bytes) -> None:
    with path.open("wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def _atomic_replace(new_path: Path, target: Path) -> None:
    """os.replace with a short retry: on Windows a reader holding the target blocks the move."""
    for attempt in range(REPLACE_ATTEMPTS):
        try:
            os.replace(new_path, target)
            return
        except PermissionError:
            if attempt == REPLACE_ATTEMPTS - 1:
                raise
            time.sleep(REPLACE_DELAY_S)


def _stage_and_replace(target: Path, data: bytes) -> None:
    """Write <target>.new in the target's own directory, then swap it in with one os.replace."""
    target.parent.mkdir(parents=True, exist_ok=True)
    new_path = target.with_name(target.name + ".new")
    try:
        _fsync_write(new_path, data)
        _atomic_replace(new_path, target)
    except BaseException:
        try:
            new_path.unlink()
        except OSError:
            pass
        raise


def _prune_releases(releases: Path, keep: int = KEEP_RELEASES) -> list[str]:
    removed: list[str] = []
    files = _releases(releases)
    for old in files[: max(0, len(files) - keep)]:
        try:
            old.unlink()
            removed.append(old.name)
        except OSError:
            pass
    return removed


def append_log(log_path: Path, action: str, before: str | None, after: str, backup: str) -> None:
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    if not log_path.exists():
        log_path.write_text(LOG_HEADER, encoding="utf-8", newline="\n")
    stamp = _utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")
    with log_path.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(f"| {stamp} | {action} | `{before or '(none)'}` | `{after}` | {backup} |\n")


def deploy(dist: Path = DIST, target: Path = TARGET, releases: Path = RELEASES, log: Path = LOG, keep: int = KEEP_RELEASES) -> dict:
    """Gate the build, back up the current page, swap the new page in atomically, log it."""
    dist, target, releases, log = Path(dist), Path(target), Path(releases), Path(log)
    if not dist.is_file():
        raise GateError(f"build output not found: {dist}")
    data = dist.read_bytes()
    problems = gate_failures(data)
    if problems:
        raise GateError("refusing to deploy " + str(dist) + ":\n  - " + "\n  - ".join(problems))
    new_sha = sha256_bytes(data)

    old_sha: str | None = None
    backup_name: str | None = None
    if target.exists():
        old = target.read_bytes()
        old_sha = sha256_bytes(old)
        releases.mkdir(parents=True, exist_ok=True)
        backup_path = _release_path(releases, _utc_now())
        backup_name = backup_path.name
        _fsync_write(backup_path, old)
        if sha256_file(backup_path) != old_sha:
            raise DeployError(f"backup hash mismatch for {backup_path}; nothing was replaced")

    _stage_and_replace(target, data)
    if sha256_file(target) != new_sha:
        raise DeployError(f"hash mismatch after replace: {target} is not the built file")
    if backup_name is not None:
        _prune_releases(releases, keep)
    append_log(log, "deploy", old_sha, new_sha, f"`{backup_name}`" if backup_name else "(none)")
    return {"old_sha256": old_sha, "new_sha256": new_sha, "backup": backup_name, "bytes": len(data), "target": str(target)}


def rollback(target: Path = TARGET, releases: Path = RELEASES, log: Path = LOG) -> dict:
    """Restore the newest saved release over the root page (one atomic os.replace)."""
    target, releases, log = Path(target), Path(releases), Path(log)
    files = _releases(releases)
    if not files:
        raise DeployError(f"no saved release in {releases}; nothing was changed")
    newest = files[-1]
    data = newest.read_bytes()
    text = data.decode("utf-8", errors="replace")
    if not data or "<html" not in text[:4096].lower():
        raise DeployError(f"refusing to restore {newest.name}: it is not an HTML page")
    bad = [marker for marker in FORBIDDEN_MARKERS if marker in text]
    if bad:
        raise DeployError(f"refusing to restore {newest.name}: it contains prototype markers ({', '.join(bad)})")
    restore_sha = sha256_bytes(data)
    old_sha = sha256_file(target) if target.exists() else None
    _stage_and_replace(target, data)
    if sha256_file(target) != restore_sha:
        raise DeployError(f"hash mismatch after rollback: {target} is not {newest.name}")
    append_log(log, "rollback", old_sha, restore_sha, f"`{newest.name}`")
    return {"old_sha256": old_sha, "new_sha256": restore_sha, "release": newest.name, "bytes": len(data), "target": str(target)}


def check(dist: Path = DIST) -> tuple[bool, str, list[str]]:
    """Run the gate on a build without changing anything."""
    dist = Path(dist)
    if not dist.is_file():
        return False, "", [f"build output not found: {dist}"]
    data = dist.read_bytes()
    problems = gate_failures(data)
    return not problems, sha256_bytes(data), problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="run the gate only; change nothing")
    parser.add_argument("--rollback", action="store_true", help="restore the newest saved release over the root page")
    parser.add_argument("--dist", type=Path, default=DIST, help="build output to deploy (default: live-ui/dist-live/index.html)")
    parser.add_argument("--target", type=Path, default=TARGET, help="page to replace (default: <repo>/index.html)")
    parser.add_argument("--releases", type=Path, default=RELEASES, help="release backup folder (default: live-ui/releases)")
    parser.add_argument("--log", type=Path, default=LOG, help="deployment log (default: docs/ui-deployments.md)")
    args = parser.parse_args(argv)
    if args.check and args.rollback:
        parser.error("choose either --check or --rollback, not both")

    if args.check:
        ok, digest, problems = check(args.dist)
        if not ok:
            print("REFUSED: " + str(args.dist), file=sys.stderr)
            for problem in problems:
                print("  - " + problem, file=sys.stderr)
            return 2
        print(f"gate ok  {digest}  {args.dist}")
        return 0

    try:
        if args.rollback:
            result = rollback(args.target, args.releases, args.log)
            print(f"rollback restored {result['release']} ({result['bytes']} bytes)")
        else:
            result = deploy(args.dist, args.target, args.releases, args.log)
            print(f"deployed {args.dist} ({result['bytes']} bytes)")
            if result["backup"]:
                print(f"backup   {result['backup']}")
        print(f"old  {result['old_sha256'] or '(none)'}")
        print(f"new  {result['new_sha256']}")
        print(f"page {result['target']}")
        return 0
    except GateError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (DeployError, OSError) as exc:
        print(f"deploy failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
