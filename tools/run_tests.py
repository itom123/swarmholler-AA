#!/usr/bin/env python3
from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IGNORED_PARTS = {"__pycache__", "node_modules", ".venv"}
SPLIT = {"test_babel_pages": 3, "test_repositories": 6, "test_repository_search": 2, "test_webapp": 3, "test_auto_sync": 3, "test_go_live": 16, "test_issues": 3}
SECONDS = {
    "test_go_live": 340.0,
    "test_auto_sync": 84.0,
    "test_issues": 42.0,
    "test_webapp": 30.0,
    "test_zlib_live": 24.0,
    "test_manycopies_live": 12.0,
    "test_zlib_accounts": 14.0,
    "test_zlib_accounts_ui": 13.0,
    "test_retrieval": 11.0,
    "test_owner_only": 7.0,
    "test_babel_pages": 66.0,
    "test_repositories": 150.0,
    "test_repository_api": 20.0,
    "test_repository_search": 40.0,
    "test_babel_covers": 16.0,
    "test_babel_vault": 16.0,
    "test_scimag_fetch": 6.0,
    "test_babel_studio": 4.0,
    "test_babel_files": 4.0,
    "test_babel_worker": 3.0,
    "test_babel_full_text": 7.0,
    "test_babel_cover_search": 3.0,
}


def modules() -> list[str]:
    return sorted(path.stem for path in ROOT.glob("test_*.py"))


def units() -> list[tuple[float, list[str]]]:
    found: list[tuple[float, list[str]]] = []
    for name in modules():
        weight = SECONDS.get(name, 1.0)
        parts = SPLIT.get(name, 1)
        if parts == 1:
            found.append((weight, [name]))
            continue
        tree = ast.parse((ROOT / (name + ".py")).read_text(encoding="utf-8"))
        tests = [
            "%s.%s.%s" % (name, node.name, item.name)
            for node in tree.body if isinstance(node, ast.ClassDef)
            for item in node.body if isinstance(item, ast.FunctionDef) and item.name.startswith("test")
        ]
        found.extend((weight / parts, tests[index::parts]) for index in range(parts))
    return found


def shards(count: int) -> list[list[str]]:
    groups: list[list[str]] = [[] for _ in range(count)]
    weights = [0.0] * count
    for weight, names in sorted(units(), key=lambda item: (-item[0], item[1])):
        index = weights.index(min(weights))
        groups[index].extend(names)
        weights[index] += weight
    return groups


def snapshot() -> set[str]:
    raw = subprocess.run(
        ["git", "status", "--porcelain=v1", "-z", "--ignored", "-uall", "--no-renames"],
        cwd=ROOT, stdout=subprocess.PIPE, check=True,
    ).stdout.decode("utf-8", "replace")
    return {entry for entry in raw.split("\0") if entry and not IGNORED_PARTS & set(entry[3:].split("/"))}


def run_shard(names: list[str]) -> tuple[int, float, str]:
    started = time.monotonic()
    proc = subprocess.run(
        [sys.executable, "-B", "-m", "unittest", "--durations", "0", *names],
        cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    return proc.returncode, time.monotonic() - started, proc.stdout.decode("utf-8", "replace")


def slowest(output: str, count: int = 5) -> str:
    seconds: dict[str, float] = {}
    for value, module in re.findall(r"^([\d.]+)s\s+\w+ \((\w+)\.", output, re.M):
        seconds[module] = seconds.get(module, 0.0) + float(value)
    ranked = sorted(seconds.items(), key=lambda item: -item[1])[:count]
    return ", ".join("%s %.0fs" % item for item in ranked if item[1] >= 1)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the Python test suite in independent shards")
    parser.add_argument("--shards", type=int, default=6)
    parser.add_argument("--shard", type=int)
    parser.add_argument("--processes", type=int, default=1, help="with --shard: run it as this many parallel processes")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    processes = 1 if args.shard is None else args.processes
    groups = shards(args.shards * processes)
    if {name.split(".")[0] for group in groups for name in group} != set(modules()):
        raise SystemExit("shards do not cover every test module")
    selected = groups if args.shard is None else groups[args.shard::args.shards]
    before = snapshot()
    failed = False
    with ThreadPoolExecutor(max_workers=len(selected)) as pool:
        for index, (code, seconds, output) in enumerate(pool.map(run_shard, selected)):
            label = args.shard if args.shard is not None else index
            verdict = next((line for line in reversed(output.splitlines()) if line.startswith(("OK", "FAILED ("))), "no result")
            print("shard %s: exit %d in %.0fs: %s; slowest: %s" % (label, code, seconds, verdict, slowest(output) or "none"))
            if code:
                failed = True
                print(output)
    leaked = sorted(snapshot() - before)
    if leaked:
        failed = True
        print("tests wrote into the repository: " + ", ".join(leaked[:20]))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
