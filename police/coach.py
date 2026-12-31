from __future__ import annotations

import difflib
import hashlib
import json
import shutil
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import claude, eye, ledger, repair

TEXTS = ("eye", "playbook", "coach")
MOST_LINES, BUDGET, MINUTES, SHOWN = 12, 1.0, 15, 12
LEAST_BROKEN, LEAST_SOUND, TURNS, MISS, LEAST_GAIN = 12, 12, 2, 3, 2
WORN, TIRED = 10, 3
JUDGED, WORSE_ALARMS, REPAIRS = 20, 0.15, 4
TASK = """Read coach-task.json in this folder and everything that it names. The text to improve is {text}.md.

Answer with one JSON object and nothing else:
{{"failure": "what went wrong, and what in the text made it happen", "expectation": "what must be better on unseen pages", "changes": [{{"old": "words that stand once in {text}.md", "new": "the words for their place"}}]}}
Use an empty list of changes if the evidence shows no reason for one. At most {lines} lines may differ. To add a line, repeat the line before it."""


def version(name: str, text: str | None = None) -> str:
    return hashlib.sha256((ledger.text(name) if text is None else text).encode()).hexdigest()[:8]


def archive() -> list[dict[str, Any]]:
    return ledger.read(ledger.HOME / "archive.json", [])


def keep(name: str, text: str) -> str:
    known = version(name, text)
    path = ledger.HOME / "archive" / f"{name}-{known}.md"
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, "utf-8", newline="\n")
    return known


def put(name: str, text: str, record: dict[str, Any]) -> None:
    before = keep(name, ledger.text(name))
    after = keep(name, text)
    ledger.write(ledger.HOME / "archive.json", [*archive(), {"at": ledger.stamp(), "text": name, "from": before, "to": after, **record}])
    if record["kept"]:
        path = ledger.HOME / f"{name}.md"
        path.with_suffix(".new").write_text(text, "utf-8", newline="\n")
        path.with_suffix(".new").replace(path)


def back(name: str, why: str = "taken back by hand") -> str:
    now = version(name)
    last = next((one for one in reversed(archive()) if one["text"] == name and one["kept"] and one["to"] == now and one["from"] != now and not one.get("back")), None)
    if last is None:
        return "There is no earlier version."
    put(name, (ledger.HOME / "archive" / f"{name}-{last['from']}.md").read_text("utf-8"), {"kept": True, "back": True, "failure": why, "expectation": "", "trial": {}})
    return f"{name}: back to {last['from']}"


def changed(old: str, changes: Any) -> str | None:
    new = old
    for one in changes if isinstance(changes, list) else ():
        if not isinstance(one, dict) or not isinstance(one.get("old"), str) or not isinstance(one.get("new"), str) or not one["old"] or new.count(one["old"]) != 1:
            return None
        new = new.replace(one["old"], one["new"])
    lines = [line for line in difflib.ndiff(old.splitlines(), new.splitlines()) if line[:2] in ("+ ", "- ")]
    return new if 0 < len(lines) <= 2 * MOST_LINES else None


def faults(entries: Sequence[dict[str, Any]], looks: Sequence[dict[str, Any] | None]) -> dict[str, Any]:
    if None in looks:
        raise eye.Away("the eye did not answer")
    missed = [at for at, (one, look) in enumerate(zip(entries, looks)) if one["broken"] and not look["broken"]]
    alarms = [at for at, (one, look) in enumerate(zip(entries, looks)) if not one["broken"] and look["broken"]]
    return {"missed": missed, "alarms": alarms, "points": MISS * len(missed) + len(alarms)}


def half(name: str) -> list[dict[str, Any]]:
    return [one for one in ledger.casebook() if one["half"] == name and ledger.shot_of(one).is_file()]


def exam() -> list[dict[str, Any]]:
    pages = half("exam")
    broken = sum(one["broken"] for one in pages)
    return pages if broken >= LEAST_BROKEN and len(pages) - broken >= LEAST_SOUND else []


def is_worn(pages: Sequence[dict[str, Any]]) -> bool:
    trials = [one for one in archive() if one["text"] == "eye" and one.get("trial", {}).get("pages")]
    if len(trials) < WORN:
        return False
    since = trials[-WORN]["at"]
    return sum(one["at"] > since for one in pages) < WORN


def try_eye(new: str) -> dict[str, Any]:
    pages = exam()
    shots = [ledger.shot_of(one) for one in pages]
    points = {}
    for name, text in (("old", ledger.text("eye")), ("new", new)):
        points[name] = [faults(pages, eye.look_all(shots, [one["layout"] for one in pages], text)) for _ in range(TURNS)]
    total = {name: {"points": sum(one["points"] for one in made), "missed": sum(len(one["missed"]) for one in made), "alarms": sum(len(one["alarms"]) for one in made)} for name, made in points.items()}
    is_better = total["old"]["points"] - total["new"]["points"] >= LEAST_GAIN and total["new"]["missed"] <= total["old"]["missed"]
    return {"pages": len(pages), "turns": TURNS, **total, "proof": is_better}


def try_playbook(new: str, case: dict[str, Any], is_unseen: bool) -> dict[str, Any]:
    made = repair.mend(case, new)
    case["cost"] += made["cost"]
    if made["pull"]:
        case.update(pull=made["pull"])
        ledger.move(case, ledger.PROPOSED, f"pull request {made['pull']}, with a better playbook")
    else:
        ledger.save(case)
    return {"case": case["id"], "unseen": is_unseen, "healed": len(made["healed"]), "rounds": made["rounds"], "cost": made["cost"], "proof": made["passed"]}


def evidence_for_eye(folder: Path) -> list[dict[str, Any]]:
    pages = half("school")
    wrong = faults(pages, eye.look_all([ledger.shot_of(one) for one in pages], [one["layout"] for one in pages])) if pages else {"missed": [], "alarms": []}
    shown = []
    for kind in ("missed", "alarms"):
        for at in wrong[kind][:SHOWN // 2]:
            name = f"{kind}-{at}.jpg"
            shutil.copyfile(ledger.shot_of(pages[at]), folder / name)
            shown.append({"picture": name, "truth": "damaged" if pages[at]["broken"] else "sound", "the eye said": "sound" if kind == "missed" else "damaged", "why": pages[at]["why"]})
    return shown


def evidence_for_playbook(folder: Path, case: dict[str, Any]) -> list[dict[str, Any]]:
    work = ledger.HOME / "work" / case["id"]
    shown = [{"history": case["history"][-6:], "fault": case["kind"], "what the judge saw": [page["why"] for page in case["pages"]]}]
    for path in [*work.glob("before-*.jpg"), *work.glob("said-*.md")]:
        shutil.copyfile(path, folder / path.name)
        shown.append({"file": path.name})
    return shown


def propose(name: str, evidence: list[dict[str, Any]], folder: Path, teacher: str) -> tuple[str | None, dict[str, Any], float]:
    (folder / f"{name}.md").write_text(ledger.text(name), "utf-8", newline="\n")
    earlier = [{key: one.get(key) for key in ("at", "failure", "expectation", "kept", "trial")} for one in archive() if one["text"] == name][-6:]
    ledger.write(folder / "coach-task.json", {"evidence": evidence, "earlier changes": earlier})
    answer = claude.ask(TASK.format(text=name, lines=MOST_LINES), folder, BUDGET, MINUTES, system=teacher)
    if not answer.is_whole:
        return None, {"failure": "the answer was incomplete", "expectation": ""}, answer.cost
    try:
        said = claude.told(answer.text)
    except ValueError:
        return None, {"failure": "no answer in the right form", "expectation": ""}, answer.cost
    return changed(ledger.text(name), said.get("changes")), {"failure": str(said.get("failure") or "")[:1500], "expectation": str(said.get("expectation") or "")[:800]}, answer.cost


def attempt(teacher: str) -> dict[str, Any]:
    stuck = [case for case in ledger.cases(ledger.STUCK) if case["kind"][1] != "device" and case.get("coached") != version("playbook")]
    is_busy = bool(ledger.cases(ledger.PROPOSED, ledger.MERGED))
    with tempfile.TemporaryDirectory(prefix="coach-", ignore_cleanup_errors=True) as place:
        folder = Path(place)
        if stuck and not is_busy:
            name, case = "playbook", stuck[0]
            goal = next((one for one in stuck[1:] if one["kind"] != case["kind"]), None) or next(iter(stuck[1:]), case)
            evidence = evidence_for_playbook(folder, case)
            for one in (case, goal):
                one["coached"] = version("playbook")
                ledger.save(one)
        elif (pages := exam()) and not is_worn(pages):
            name, evidence = "eye", evidence_for_eye(folder)
        else:
            return {"text": "", "kept": False, "cost": 0.0, "why": "too few pages for an exam"}
        if not evidence:
            return {"text": name, "kept": False, "cost": 0.0, "why": "no failure to learn from"}
        new, record, cost = propose(name, evidence, folder, teacher)
    if new is None or ledger.is_stopped():
        return {"text": name, "kept": False, "cost": cost, "why": "no change: " + record["failure"][:300]}
    trial = try_eye(new) if name == "eye" else try_playbook(new, goal, goal is not case)
    put(name, new, {"kept": trial["proof"], "trial": trial, **record})
    return {"text": name, "kept": trial["proof"], "cost": cost + trial.get("cost", 0.0), "why": record["failure"][:300]}


def share(rows: Sequence[dict[str, Any]], name: str) -> float:
    return sum(bool(row.get(name)) for row in rows) / len(rows) if rows else 0.0


def undo() -> str:
    for name, act, good, least in (("eye", "judge", "broken", JUDGED), ("playbook", "repair", "passed", REPAIRS)):
        last = next((one for one in reversed(archive()) if one["text"] == name and one["kept"]), None)
        if not last or last.get("back") or last["to"] != version(name):
            continue
        rows = [row for row in ledger.runs(ledger.ago(days=180), act) if row["ok"] and (act != "judge" or not row["case"])]
        before, after = [row for row in rows if row["at"] < last["at"]][-2 * least:], [row for row in rows if row["at"] > last["at"]]
        if len(before) >= least and len(after) >= least and share(after, good) < share(before, good) - WORSE_ALARMS:
            return back(name, f"worse in real work: {share(before, good):.2f} before, {share(after, good):.2f} after")
    return ""


def run() -> str:
    undone = undo()
    past = ledger.runs(ledger.ago(days=400), "coach")
    is_tired = len(past) >= TIRED and not any(row.get("kept") for row in past[-TIRED:])
    teacher, record, cost = ledger.text("coach"), None, 0.0
    if is_tired:
        with tempfile.TemporaryDirectory(prefix="coach-", ignore_cleanup_errors=True) as place:
            new, record, cost = propose("coach", [{"runs without a gain": past[-TIRED:]}], Path(place), teacher)
            teacher = new or teacher
    made = attempt(teacher)
    if record and teacher != ledger.text("coach"):
        put("coach", teacher, {"kept": made["kept"], "trial": {"text": made["text"], "proof": made["kept"]}, **record})
    ledger.log("coach", cost=cost + made["cost"], kept=made["kept"], text=made["text"], why=made["why"], undone=undone, coach=version("coach"))
    return f"{made['text'] or 'nothing'}: {'kept' if made['kept'] else 'not kept'}, {made['why']}"


def report() -> str:
    repairs = [row for row in ledger.runs(ledger.ago(days=400), "repair") if row["ok"]]
    healed = sum(int(row.get("healed") or 0) for row in repairs if row.get("passed"))
    lines = [f"task gain: {healed} pages repaired in {sum(bool(row.get('passed')) for row in repairs)} of {len(repairs)} repairs, ${sum(row['cost'] for row in repairs):.2f}"]
    kept = [one for one in archive() if one["kept"] and not one.get("back")]
    for one in (one for one in kept if one["text"] == "eye"):
        trial = one["trial"]
        lines.append(f"retained gain, eye {one['to']}: {trial['old']['points']} to {trial['new']['points']} fault points on {trial['pages']} unseen pages")
    by_book = {name: [row for row in repairs if row.get("playbook") == name] for name in dict.fromkeys(row.get("playbook") for row in repairs)}
    if len(by_book) > 1:
        lines.append("retained gain, playbook: " + ", ".join(f"{name} {share(rows, 'passed'):.0%} of {len(rows)}" for name, rows in by_book.items()))
    if len(lines) == 1:
        lines.append("retained gain: not shown yet")
    teachers = [one for one in kept if one["text"] == "coach"]
    if teachers:
        rows = ledger.runs(ledger.ago(days=400), "coach")
        before, after = [row for row in rows if row["at"] < teachers[-1]["at"]], [row for row in rows if row["at"] > teachers[-1]["at"]]
        lines.append(f"improver gain: {share(before, 'kept'):.0%} of {len(before)} runs gave a gain before, {share(after, 'kept'):.0%} of {len(after)} after")
    else:
        lines.append("improver gain: not shown yet")
    return "\n".join(lines)
