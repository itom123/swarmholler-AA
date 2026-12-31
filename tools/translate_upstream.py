#!/usr/bin/env python3
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, NamedTuple

from reader_upstream import CHECK_SECONDS, REST_SECONDS, choose, refuse, short

__all__ = ["CHECK_SECONDS", "REST_SECONDS", "choose", "refuse", "short"]
ROOT = Path(__file__).resolve().parent.parent
FORK = "itom123/translate-book"
PARENT = "deusyu/translate-book"
BRANCH = "main"
FOLDER = "babel/translate_book"
PIN_FILE = f"{FOLDER}/pin.json"
RULES_FILE = f"{FOLDER}/rules.md"
LICENCE_FILE = f"{FOLDER}/LICENSE"
UNSYNCED_CHECKS = 4
OPEN_LICENCES = ("MIT", "MIT-0", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD", "CC0-1.0", "Unlicense")
START = "请翻译markdown文件为 {TARGET_LANGUAGE}."
END = "\n---\n"
RULE = re.compile(r"(?m)^(\d+)\. ")
WANTED = ("保证格式和语义准确翻译内容自然流畅", "只输出翻译后的正文内容", "表达清晰简洁", "术语一致性")
TERM_PLACE = "{TERM_TABLE}"
CONTEXT_PLACE = "{NEIGHBOR_CONTEXT}"
SCHEMA = re.compile(r"(?m)^GLOSSARY_SCHEMA_VERSION = (\d+)$")
OUR_SCHEMA = 2
MOST_LETTERS = 6000
STRANGE = re.compile(r"https?://|www\.|[\x00-\x08\x0b-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")


class Refused(Exception):
    pass


class Version(NamedTuple):
    commit: str
    rules: str
    licence: str


def rules_of(skill: str) -> str:
    skill = skill.replace("\r\n", "\n")
    _, start, rest = skill.partition(START)
    body, end, _ = rest.partition(END)
    if not start or not end:
        raise Refused("the translation prompt is not where it was")
    head, _, context = body.partition("邻居上下文")
    marks = [*RULE.finditer(head)]
    rules = [head[mark.end():(marks[at + 1].start() if at + 1 < len(marks) else len(head))].strip() for at, mark in enumerate(marks)]
    found = []
    for wanted in WANTED:
        same = [rule for rule in rules if rule.startswith(wanted)]
        if len(same) != 1:
            raise Refused(f"the rule “{wanted}” is not in the prompt once")
        found.append(same[0])
    if TERM_PLACE not in found[-1] or CONTEXT_PLACE not in context:
        raise Refused("the places for the terms and the context are gone")
    text = "\n".join(f"{number}. {rule}" for number, rule in enumerate(found, 1)) + "\n"
    if len(text) > MOST_LETTERS or STRANGE.search(text):
        raise Refused("the rules are too long, or have an address or hidden letters")
    return text


def check_glossary(source: str) -> None:
    found = SCHEMA.search(source)
    if not found or int(found[1]) != OUR_SCHEMA:
        raise Refused(f"the glossary has another form than version {OUR_SCHEMA}")


def version_of(read: Callable[[str], str], commit: str, licence: str) -> Version:
    if licence not in OPEN_LICENCES:
        raise Refused(f"it has other licence terms: {licence or 'none'}")
    check_glossary(read("scripts/glossary.py"))
    return Version(commit, rules_of(read("SKILL.md")), read("LICENSE").replace("\r\n", "\n"))


def pinned(root: Path = ROOT) -> dict[str, Any]:
    return json.loads((root / PIN_FILE).read_text(encoding="utf-8"))


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write(root: Path, version: Version) -> list[str]:
    (root / FOLDER).mkdir(parents=True, exist_ok=True)
    pin = {"fork": FORK, "parent": PARENT, "commit": version.commit, "rules": digest(version.rules)}
    for name, text in ((PIN_FILE, json.dumps(pin, indent=2) + "\n"), (RULES_FILE, version.rules), (LICENCE_FILE, version.licence)):
        (root / name).write_text(text, encoding="utf-8", newline="\n")
    return [PIN_FILE, RULES_FILE, LICENCE_FILE]


def is_same(root: Path, version: Version) -> bool:
    return all((root / name).read_text(encoding="utf-8") == text for name, text in ((RULES_FILE, version.rules), (LICENCE_FILE, version.licence)))


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True, encoding="utf-8", timeout=60).stdout.strip()


def sync_fork(memory: dict[str, Any], call: Callable[..., str] = gh, fork: str = FORK) -> str | None:
    try:
        call("api", "-X", "POST", f"repos/{fork}/merge-upstream", "-f", f"branch={BRANCH}")
    except (RuntimeError, subprocess.CalledProcessError) as failure:
        memory["unsynced"] = memory.get("unsynced", 0) + 1
        return str(failure)[-300:] if memory["unsynced"] == UNSYNCED_CHECKS else None
    memory.pop("unsynced", None)
    return None


def bring(commit: str = "", call: Callable[..., str] = gh) -> Version:
    commit = commit or newest(call)
    licence = call("api", f"repos/{FORK}", "--jq", '.license.spdx_id // ""')

    def read(name: str) -> str:
        return base64.b64decode(call("api", f"repos/{FORK}/contents/{name}?ref={commit}", "--jq", ".content")).decode("utf-8")

    return version_of(read, commit, licence)


def newest(call: Callable[..., str] = gh, fork: str = FORK) -> str:
    return call("api", f"repos/{fork}/commits/{BRANCH}", "--jq", ".sha")


def titles_between(old: str, new: str, call: Callable[..., str] = gh) -> list[str]:
    return json.loads(call("api", f"repos/{FORK}/compare/{old}...{new}", "--jq", '[.commits[].commit.message | split("\\n")[0]]'))


def describe(old: dict[str, Any], new: Version, titles: list[str]) -> str:
    plain = [" ".join(title.replace("`", "'").split())[:200] for title in titles]
    changed = "The translation rules change. Books that are translated already stay as they are." if old["rules"] != digest(new.rules) else "The translation rules stay the same."
    return "\n".join([
        f"The translation rules go from translate-book `{old['commit'][:7]}` to [`{new.commit[:7]}`](https://github.com/{FORK}/compare/{old['commit'][:12]}...{new.commit[:12]}).", "",
        *([f"- `{title}`" for title in plain[-30:]] or ["- no commit titles"]), "", changed, "",
        "If CI fails: change our files only. [docs/TRANSLATION.md](https://github.com/itom123/swarmholler-AA/blob/main/docs/TRANSLATION.md#newer-versions-of-translate-book) has the rules.",
    ])


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare the translation rules with the fork, or take a version of them")
    parser.add_argument("--take", metavar="COMMIT", nargs="?", const="", help="write this version, or the newest one, into this folder")
    args = parser.parse_args()
    try:
        version = bring(args.take or ("" if args.take is not None else pinned()["commit"]))
    except Refused as reason:
        print(f"not ok - {reason}")
        return 1
    if args.take is not None:
        print("\n".join(write(ROOT, version)))
        return 0
    same = version.rules == (ROOT / RULES_FILE).read_text(encoding="utf-8")
    print("ok - the rules equal the fork" if same else "not ok - the rules differ from the fork")
    return int(not same)


if __name__ == "__main__":
    sys.exit(main())
