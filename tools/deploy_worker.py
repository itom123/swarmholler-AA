#!/usr/bin/env python3
"""Check, deploy, or roll back the one-shot worker with explicit hash evidence."""

from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCAL_WORKER = ROOT / "sg_worker.py"
DEPLOY_LOG = ROOT / "docs" / "worker-deployments.md"
REMOTE_WORKER = "/usr/local/lib/swarmholler/sg_worker.py"
REMOTE_TEMP = "/tmp/swarmholler-sg_worker.new"


def local_hash():
    data = LOCAL_WORKER.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def ssh_bin():
    return shutil.which("ssh") or ("C:/Windows/System32/OpenSSH/ssh.exe" if sys.platform == "win32" else "ssh")


def scp_bin():
    return shutil.which("scp") or ("C:/Windows/System32/OpenSSH/scp.exe" if sys.platform == "win32" else "scp")


def ssh_args(host, command):
    if not re.fullmatch(r"[A-Za-z0-9._-]+", host):
        raise ValueError("Invalid SSH alias")
    return [
        ssh_bin(),
        "-T",
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ConnectTimeout=15",
        "--",
        host,
        command,
    ]


def run(command, *, capture=False):
    return subprocess.run(
        command,
        check=True,
        text=True,
        capture_output=capture,
    )


def remote_hash(host, remote=REMOTE_WORKER):
    result = run(ssh_args(host, f"sha256sum {remote}"), capture=True)
    line = (result.stdout or "").strip().split()
    if not line or not re.fullmatch(r"[0-9a-f]{64}", line[0]):
        raise RuntimeError("Remote worker hash could not be parsed")
    return line[0]


def dirty_worker():
    result = subprocess.run(
        ["git", "status", "--porcelain", "--", "sg_worker.py"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=True,
    )
    return bool(result.stdout.strip())


def append_log(action, host, remote_sha, note=""):
    DEPLOY_LOG.parent.mkdir(parents=True, exist_ok=True)
    if not DEPLOY_LOG.exists():
        DEPLOY_LOG.write_text("# Worker deployments\n\n| UTC time | Action | Host | SHA-256 | Note |\n|---|---|---|---|---|\n", encoding="utf-8")
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with DEPLOY_LOG.open("a", encoding="utf-8") as stream:
        stream.write(f"| {stamp} | {action} | {host} | `{remote_sha}` | {note} |\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--deploy", action="store_true")
    parser.add_argument("--rollback", action="store_true")
    parser.add_argument("--host", default="sg-01")
    args = parser.parse_args()
    ack = sum(bool(value) for value in (args.check, args.deploy, args.rollback))
    if ack != 1:
        parser.error("Choose exactly one of --check, --deploy, --rollback")
    if not re.fullmatch(r"[A-Za-z0-9._-]+", args.host):
        parser.error("Invalid SSH alias")
    local = local_hash()
    if args.check:
        remote = remote_hash(args.host)
        print(f"local  {local}")
        print(f"remote {remote}")
        return 0 if local == remote else 1
    if args.deploy:
        if dirty_worker():
            print("Refusing to deploy: sg_worker.py has uncommitted changes.", file=sys.stderr)
            return 2
        previous = remote_hash(args.host)
        run([scp_bin(), "-q", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
             str(LOCAL_WORKER), f"{args.host}:{REMOTE_TEMP}"])
        run(ssh_args(args.host, f"cp -p {REMOTE_WORKER} {REMOTE_WORKER}.prev && install -o root -g root -m 0755 {REMOTE_TEMP} {REMOTE_WORKER} && rm -f {REMOTE_TEMP}"))
        current = remote_hash(args.host)
        if current != local:
            raise RuntimeError(f"remote hash mismatch after install: {current} != {local}")
        print(f"deployed {current}")
        append_log("deploy", args.host, current, f"previous `{previous}`")
        return 0
    previous = remote_hash(args.host, REMOTE_WORKER + ".prev")
    run(ssh_args(args.host, f"cp -p {REMOTE_WORKER}.prev {REMOTE_WORKER} && chmod 0755 {REMOTE_WORKER}"))
    current = remote_hash(args.host)
    if current != previous:
        raise RuntimeError(f"rollback hash mismatch: {current} != {previous}")
    print(f"rolled back {current}")
    append_log("rollback", args.host, current, "restored .prev")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
