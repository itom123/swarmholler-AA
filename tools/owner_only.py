#!/usr/bin/env python3
from __future__ import annotations

import argparse
import ast
import fnmatch
import os
import re
import subprocess
from pathlib import Path

OWNER_ONLY = (
    ".github/*", ".claude/*", ".gitignore", ".gitattributes", "AGENTS.md", "CLAUDE.md",
    "ops/*", "tools/auto_sync.py", "tools/issues.py", "tools/owner_only.py", "tools/run_tests.py", "tools/deploy_*.py",
    "tools/go_live.py", "tools/tool_guard.py", "tools/launch_service.py", "data_home.py", "test_go_live.py", "test_tool_guard.py",
    "test_auto_sync.py", "test_issues.py", "test_owner_only.py", "sg_worker.py", "sg_tunnel.py", "requirements.txt",
    "babel/requirements.txt", "babel/worker-system-prompt.md", "upstreams.lock.json",
    "*package.json", "*package-lock.json", "*vite.config.ts", "*.cmd", "*.command", "*.ps1",
    "index.html", "babel/frontend/dist-live/*",
    "police/*", "tools/page_police.py", "test_police_*.py", "babel/reader/measure.js", "babel/reader/witness.js", "test_reader_measure.mjs", "test_reader_witness.mjs",
)
SCHEMA = re.compile(
    r"\bcreate\s+(?:unique\s+|virtual\s+)?(?:table|index|trigger|view)\b|\balter\s+table\b"
    r"|\bdrop\s+(?:table|index|trigger|view|column)\b|\bpragma\s+user_version\s*=",
    re.I,
)


def git(*args: str, cwd: Path | None = None) -> bytes:
    return subprocess.run(["git", *args], cwd=cwd, check=True, stdout=subprocess.PIPE).stdout


def owner_paths(paths: list[str]) -> list[str]:
    return [p for p in paths if any(fnmatch.fnmatchcase(p, pattern) for pattern in OWNER_ONLY)]


def reads_database(path: str) -> bool:
    return path.endswith((".py", ".sql")) or path == "swarmholler"


def database_code(source: bytes) -> list[str]:
    parts = []
    for statement in ast.parse(source).body:
        for item in statement.body if isinstance(statement, ast.ClassDef) else [statement]:
            text = " ".join(node.value for node in ast.walk(item) if isinstance(node, ast.Constant) and isinstance(node.value, str))
            if SCHEMA.search(text):
                parts.append(ast.dump(item))
    return sorted(parts)


def changes_schema(path: str, before: bytes, after: bytes) -> bool:
    if path.endswith(".sql"):
        return before.split() != after.split()
    if not reads_database(path) or path.rsplit("/", 1)[-1].startswith("test_"):
        return False
    try:
        return database_code(before) != database_code(after)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return True


def reasons(base: str, head: str, cwd: Path | None = None) -> list[str]:
    start = git("merge-base", base, head, cwd=cwd).decode().strip()
    status = git("diff", "--name-status", "-z", "--no-renames", start, head, cwd=cwd).decode("utf-8", "replace").split("\0")
    changes = dict(zip(status[1::2], status[0::2]))
    found = ["%s (owner-only)" % path for path in owner_paths(list(changes))]
    for path, kind in changes.items():
        if not reads_database(path):
            continue
        before = b"" if kind == "A" else git("show", "%s:%s" % (start, path), cwd=cwd)
        after = b"" if kind == "D" else git("show", "%s:%s" % (head, path), cwd=cwd)
        if changes_schema(path, before, after):
            found.append("%s (database schema)" % path)
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="List the changes in a commit range that need the owner's approval")
    parser.add_argument("base")
    parser.add_argument("head")
    parser.add_argument("--report", type=Path, help="write the list as Markdown to this file")
    args = parser.parse_args(argv)
    found = reasons(args.base, args.head)
    lines = ["`%s`" % re.sub(r"[^\w./() -]", "?", reason) for reason in found]
    print("\n".join(lines) or "nothing needs the owner")
    if args.report:
        args.report.write_text("".join("- %s\n" % line for line in lines[:50]), encoding="utf-8")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write("hold=%s\n" % ("true" if found else "false"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
