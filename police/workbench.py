from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Any

sys.path[0] = str(Path(__file__).resolve().parent.parent)
from police import darkroom

READER = re.compile(r"babel/reader/[\w.-]+\.js")
TESTS = re.compile(r"test_reader_[\w-]+\.mjs")
WORDS = "docs/TRANSLATION.md"
JUDGES = ("babel/reader/measure.js", "babel/reader/witness.js")
MOST_CALLS, MOST_LETTERS, TEST_SECONDS, TESTS_AT_ONCE = 40, 6000, 120, 4
HIDDEN = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
TOOLS = [
    {"name": "run_tests", "description": "Run all tests of the reader in your clone. It answers with the failed tests and their messages.", "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "photograph", "description": "Open a page of the case in the real reader with your changes. It answers with the measured numbers, a picture of the page, and the name of a JSON file in the folder of the case: `source` has the lines and blocks that the reader found, `set` has the lines that it printed.", "inputSchema": {"type": "object", "properties": {"page": {"type": "integer", "minimum": 0, "description": "the number of the page in the case, from 0"}}, "required": ["page"], "additionalProperties": False}},
]


def git(clone: Path, *arguments: str) -> str:
    return subprocess.run([shutil.which("git"), "-C", str(clone), *arguments], stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, check=True, timeout=60, **HIDDEN).stdout.decode("utf-8", "replace")


def changed(clone: Path, base: str) -> list[str]:
    known = git(clone, "diff", "--name-only", "--no-renames", "-z", base).split("\0")
    new = git(clone, "ls-files", "--others", "-z").split("\0")
    return sorted({name for name in (*known, *new) if name})


def strangers(names: list[str]) -> list[str]:
    return [name for name in names if name in JUDGES or not (READER.fullmatch(name) or TESTS.fullmatch(name) or name == WORDS)]


def brought(source: Path, target: Path, name: str) -> str:
    (target / name).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source / name, target / name)
    return name


@contextmanager
def tree_at(clone: Path, commit: str) -> Iterator[Path]:
    with tempfile.TemporaryDirectory(prefix="tree-", ignore_cleanup_errors=True) as folder:
        tree = Path(folder).resolve() / "tree"
        git(clone, "worktree", "add", "--quiet", "--detach", str(tree), commit)
        try:
            yield tree
        finally:
            git(clone, "worktree", "remove", "--force", str(tree))


def run_tests(clone: Path, only: Sequence[str] = ()) -> tuple[bool, str]:
    files = list(only) or sorted(path.name for path in clone.glob("test_reader_*.mjs"))
    with ThreadPoolExecutor(TESTS_AT_ONCE) as pool:
        wrong = [said for said in pool.map(partial(run_file, clone), files) if said]
    return not wrong, "\n".join(wrong)[:MOST_LETTERS] or f"All tests passed ({len(files)} files)."


def run_file(clone: Path, name: str) -> str:
    command = [shutil.which("node"), "--permission", f"--allow-fs-read={clone}", "--test-isolation=none", "--test-reporter=tap", "--test", name]
    kept = {key: value for key, value in os.environ.items() if key.upper() in darkroom.KEPT_ENVIRONMENT}
    try:
        done = subprocess.run(command, cwd=clone, env=kept, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=TEST_SECONDS, **HIDDEN)
    except subprocess.TimeoutExpired:
        return f"{name} did not finish in {TEST_SECONDS} seconds."
    return "" if done.returncode == 0 else f"{name}\n{failures(done.stdout.decode('utf-8', 'replace'))}"


def failures(said: str) -> str:
    lines, kept, inside = said.splitlines(), [], False
    for line in lines:
        text = line.strip()
        if text.startswith("not ok"):
            inside = True
        elif text.startswith(("ok ", "# Subtest", "1..")):
            inside = False
        if inside and not text.startswith(("duration_ms", "type:", "at ", "async ")):
            kept.append(line)
    return ("\n".join(kept) or said)[-MOST_LETTERS:]


class Workbench:
    def __init__(self, clone: Path, base: str, pages: list[dict[str, Any]], folder: Path) -> None:
        self.clone, self.base, self.pages, self.folder, self.calls = clone, base, pages, folder, 0

    def call(self, name: str, given: dict[str, Any]) -> list[dict[str, Any]]:
        self.calls += 1
        if self.calls > MOST_CALLS:
            return [say("The workbench is closed for this round. Finish with what you have.")]
        if outside := strangers(changed(self.clone, self.base)):
            return [say("Take these changes back first, they are not allowed: " + ", ".join(outside[:10]))]
        return [say(run_tests(self.clone)[1])] if name == "run_tests" else self.photograph(given.get("page"))

    def photograph(self, number: Any) -> list[dict[str, Any]]:
        if type(number) is not int or not 0 <= number < len(self.pages):
            return [say(f"The case has the pages 0 to {len(self.pages) - 1}.")]
        picture = self.folder / f"try-{self.calls}.jpg"
        try:
            made = darkroom.develop(self.clone, self.pages[number], picture)
        except darkroom.Unseen as trouble:
            return [say(f"The page could not be opened: {trouble}")]
        answer = [say(json.dumps({"numbers": made["numbers"], "errors": made["errors"], "file": str(picture.with_suffix(".json"))}))]
        if picture.is_file():
            answer.append({"type": "image", "data": base64.b64encode(picture.read_bytes()).decode(), "mimeType": "image/jpeg"})
        return answer


def say(text: str) -> dict[str, str]:
    return {"type": "text", "text": text}


def answer(bench: Workbench, asked: dict[str, Any]) -> dict[str, Any] | None:
    method, given = asked.get("method"), asked.get("params") or {}
    if "id" not in asked:
        return None
    if method == "initialize":
        result = {"protocolVersion": given.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}}, "serverInfo": {"name": "workbench", "version": "1"}}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call" and given.get("name") in {tool["name"] for tool in TOOLS}:
        result = {"content": bench.call(given["name"], given.get("arguments") or {})}
    elif method == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": asked["id"], "error": {"code": -32601, "message": "unknown"}}
    return {"jsonrpc": "2.0", "id": asked["id"], "result": result}


def main(arguments: list[str]) -> None:
    clone, base, case, folder = arguments
    bench = Workbench(Path(clone).resolve(), base, json.loads(Path(case).read_text("utf-8"))["pages"], Path(folder))
    for line in sys.stdin.buffer:
        if line.strip() and (said := answer(bench, json.loads(line))):
            sys.stdout.buffer.write(json.dumps(said).encode() + b"\n")
            sys.stdout.buffer.flush()


if __name__ == "__main__":
    main(sys.argv[1:])
