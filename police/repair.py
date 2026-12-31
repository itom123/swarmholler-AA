from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import claude, darkroom, gate, ledger, workbench

ROOT = Path(__file__).resolve().parent.parent
ROUNDS, BUDGET, MINUTES, SHOWN = 2, 4.0, 40, 3
FAULTS = {"overlap": "lines on other lines", "giant": "type that is too large", "tiny": "type that is too small", "cut": "text cut at the edge", "mixed": "old print between the new words"}
TOOLS = ("Read", "Edit", "Write", "Grep", "Glob")
BENCH = ("mcp__workbench__run_tests", "mcp__workbench__photograph")


def issue_tool() -> Any:
    if str(ROOT / "tools") not in sys.path:
        sys.path.append(str(ROOT / "tools"))
    import issues

    return issues


def git(folder: Path, *arguments: str, minutes: float = 5) -> str:
    base = issue_tool().base
    done = subprocess.run(base.git_command(*arguments), cwd=folder, env={**base.BASE_ENV, **base.login_env()}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60 * minutes, check=False, **claude.HIDDEN)
    if done.returncode:
        raise claude.Away(f"git {arguments[0]}: {done.stderr.decode('utf-8', 'replace').strip()[-300:]}")
    return done.stdout.decode("utf-8", "replace").strip()


def address() -> str:
    return f"https://github.com/{issue_tool().REPO}.git"


def workshop() -> Path:
    clone = ledger.HOME / "clone"
    if not (clone / ".git").is_dir():
        shutil.rmtree(clone, ignore_errors=True)
        clone.parent.mkdir(parents=True, exist_ok=True)
        git(clone.parent, "clone", "--quiet", "--no-checkout", "--single-branch", "--branch", "main", address(), str(clone), minutes=20)
    git(clone, "remote", "set-url", "origin", address())
    for key in ("user.name", "user.email"):
        git(clone, "config", key, git(ROOT, "config", "--get", key))
    git(clone, "worktree", "prune")
    git(clone, "fetch", "--quiet", "--prune", "origin", "+refs/heads/main:refs/remotes/origin/main")
    git(clone, "push", "--quiet", "--dry-run", "--force", "origin", "refs/remotes/origin/main:refs/heads/police/login-check")
    return clone


def fresh(clone: Path, branch: str, commit: str) -> str:
    git(clone, "checkout", "--quiet", "--force", "-B", branch, commit)
    git(clone, "clean", "-fdxq")
    return git(clone, "rev-parse", "HEAD")


def prompt(case: dict[str, Any], folder: Path, pages: list[dict[str, Any]], before: str, playbook: str) -> str:
    seen = "\n".join(f"- Page {at}: {folder / f'before-{at}.jpg'} and {folder / f'before-{at}.json'}. What the judge saw: {page['why']}" for at, page in enumerate(pages))
    return f"{playbook}\n\n## The case\n\nThe fault: {FAULTS[case['kind'][0]]}. The form of the books: {case['kind'][1]}.\n\n{seen}\n" + (f"\n## The gate refused your last change\n\nYour change is still in the clone. Improve it, or take it back and start again.\n\n{before}\n" if before else "")


def set_up(clone: Path, base: str, folder: Path) -> Path:
    path = folder / "workbench.json"
    needed = {name: os.environ[name] for name in ("TMP", "TEMP", "BABEL_DATA_DIR", "BABEL_PAGE", "BABEL_READING_ROOM_ROOT", "SWARMHOLLER_POLICE_DIR") if os.environ.get(name)}
    ledger.write(path, {"mcpServers": {"workbench": {"command": sys.executable.replace("pythonw", "python"), "args": ["-B", str(ROOT / "police" / "workbench.py"), str(clone), base, str(folder / "case.json"), str(folder)], "env": needed}}})
    return path


def photograph(tree: Path, case: dict[str, Any], folder: Path) -> list[dict[str, Any]]:
    pages = sorted(case["pages"], key=lambda page: -page["harm"])
    made = darkroom.develop_many(tree, pages, folder / "shots")
    seen = [at for at, one in enumerate(made) if one["numbers"]]
    for at in seen:
        shutil.copyfile(folder / "shots" / f"{at}.json", (ledger.folder_of(case) / pages[at]["shot"]).with_suffix(".json"))
    for new, at in enumerate(seen[:SHOWN]):
        for kind in (".jpg", ".json"):
            shutil.copyfile(folder / "shots" / f"{at}{kind}", folder / f"before-{new}{kind}")
    shutil.rmtree(folder / "shots")
    return [pages[at] for at in seen[:SHOWN]]


def ask(case: dict[str, Any], words: str, clone: Path, base: str, folder: Path) -> claude.Answer:
    try:
        made = claude.ask(words, clone, BUDGET, MINUTES, tools=TOOLS, beside=folder, workbench=set_up(clone, base, folder), bench_tools=BENCH)
    except claude.Late:
        ledger.log("agent", case["id"], ok=False, cost=BUDGET, trouble="it did not finish in time")
        raise
    ledger.log("agent", case["id"], cost=made.cost, seconds=made.seconds)
    return made


def takes(clone: Path, patch: Path) -> bool:
    try:
        git(clone, "apply", "--3way", str(patch))
        return True
    except claude.Away:
        git(clone, "reset", "--quiet", "--hard")
        return False


def mend(case: dict[str, Any], playbook: str = "", publish: bool = True) -> dict[str, Any]:
    folder, proofs = ledger.HOME / "work" / case["id"], ledger.HOME / "work" / f"{case['id']}-proofs"
    unsent = ledger.HOME / "work" / f"{case['id']}.patch"
    for one in (folder, proofs):
        shutil.rmtree(one, ignore_errors=True)
        one.mkdir(parents=True)
    clone = workshop()
    branch = f"police/{case['id']}"
    base = fresh(clone, branch, "origin/main")
    answer, before = {"passed": False, "cost": 0.0, "rounds": 0, "why": "", "healed": [], "pull": 0}, ""
    with workbench.tree_at(clone, base) as old:
        pages = photograph(old, case, folder)
        if not pages:
            return answer | {"why": "The darkroom cannot open a page of the case."}
        ledger.write(folder / "case.json", {"pages": [ledger.page_of(page) for page in pages]})
        for turn in range(ROUNDS):
            if ledger.is_stopped():
                return answer | {"why": "stopped"}
            if turn or playbook or not unsent.is_file() or not takes(clone, unsent):
                made = ask(case, prompt(case, folder, pages, before, playbook or ledger.text("playbook")), clone, base, folder)
                answer.update(cost=answer["cost"] + made.cost)
                (folder / f"said-{turn}.md").write_text(made.text, "utf-8")
                if not workbench.changed(clone, base):
                    return answer | {"why": "no change: " + made.text[-1200:]}
            answer.update(rounds=turn + 1)
            try:
                passed = gate.check(clone, old, base, case, proofs)
            except gate.Refused as refused:
                before = str(refused)
                ledger.log("gate", case["id"], ok=False, why=before[:600])
                continue
            ledger.log("gate", case["id"], healed=len(passed["healed"]), moved=passed["moved"])
            answer.update(passed=True, healed=passed["healed"], why="")
            unsent.write_text(workbench.git(clone, "diff", base, "--", *passed["files"]), "utf-8", newline="\n")
            if publish and not ledger.is_stopped():
                answer["pull"] = put_out(clone, base, branch, case, passed)
                unsent.unlink()
            return answer
    return answer | {"why": before}


def put_out(clone: Path, base: str, branch: str, case: dict[str, Any], passed: dict[str, Any]) -> int:
    tool = issue_tool()
    what, form = FAULTS[case["kind"][0]], case["kind"][1]
    git(clone, "add", "--", *passed["files"])
    title = f"Translated pages: repair {what}"
    git(clone, "commit", "-q", "-m", f"{title}\n\nCo-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>")
    if refusal := rules_say_no(clone, base):
        raise claude.Away("the rules of the repository: " + refusal)
    git(clone, "push", "--quiet", "--force", "--no-follow-tags", "origin", f"{branch}:refs/heads/{branch}")
    body = "\n".join([
        f"The page police found {what} on translated pages ({form}) and repaired the reader.", "",
        f"- {len(passed['healed'])} of {len(case['pages'])} pages of the case are right now. A new judge looked at the pictures.",
        "- All tests of the reader pass. The new test fails with the old reader.",
        f"- Old and new reader side by side on {gate.SOUND_PAGES + gate.OTHER_PAGES} other pages at most: {passed['moved']} changed, none is worse.", "",
        "`docs/POLICE.md` explains the page police.", "", "🤖 Generated with [Claude Code](https://claude.com/claude-code)",
    ])
    known = json.loads(tool.gh("pr", "list", "-R", tool.REPO, "--state", "open", "--head", branch, "--json", "number"))
    number = int(known[0]["number"]) if known else int(tool.gh("pr", "create", "-R", tool.REPO, "--base", "main", "--head", branch, "--title", title, "--body-file", "-", stdin=body).rsplit("/", 1)[-1])
    tool.set_to_merge(number, branch, git(clone, "rev-parse", "HEAD"))
    return number


def rules_say_no(clone: Path, base: str) -> str:
    done = subprocess.run([sys.executable.replace("pythonw", "python"), "-B", str(clone / "tools" / "auto_sync.py"), "--check-range", base, "HEAD"], cwd=clone, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300, check=False, **claude.HIDDEN)
    return done.stdout.decode("utf-8", "replace")[-600:] if done.returncode else ""
