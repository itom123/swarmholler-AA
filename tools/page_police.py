#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
sys.path.append(str(ROOT / "babel"))
import traffic
from police import coach, darkroom, eye, gate, judge, ledger, patrol, release, repair

MOST_READ, MOST_PATROLLED = 12, 8
DAILY = {"eye": 0.30, "patrol": 240, "judge": 30, "repair": 3}
MONTHLY = 60.0
ENOUGH_DOUBTS, ENOUGH_CASES, JUDGED_AT_ONCE, SURE_PAGES = 12, 6, 4, 3
TRIES, REST_HOURS, RETRY_HOURS, COACH_DAYS = 2, 20, 2, 7
QUIET_CPUS = 0xFF
FORMS = {True: "typed", False: "scan"}


def calm() -> None:
    place = ledger.HOME / "tmp"
    place.mkdir(parents=True, exist_ok=True)
    for old in place.iterdir():
        if old.stat().st_mtime < time.time() - 86400:
            shutil.rmtree(old, ignore_errors=True) if old.is_dir() else old.unlink(missing_ok=True)
    os.environ.update(TMP=str(place), TEMP=str(place))
    tempfile.tempdir = str(place)
    if os.name == "nt":
        import ctypes

        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        mine = ctypes.c_void_p(kernel.GetCurrentProcess())
        kernel.SetPriorityClass(mine, 0x4000)
        kernel.SetProcessAffinityMask(mine, ctypes.c_size_t(QUIET_CPUS))


def done_today(act: str) -> int:
    return sum(not row["case"] or act != "judge" for row in ledger.runs(ledger.today(), act))


def has_money(reserve: float) -> bool:
    return ledger.spent(ledger.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0), "judge", "agent", "coach") + reserve <= MONTHLY


def inbox() -> Path:
    return darkroom.library_data() / "police" / "inbox"


def reported() -> list[dict[str, Any]]:
    found, old = [], time.time() - 3 * 86400
    for path in inbox().glob("*.json"):
        row = ledger.read(path, {})
        if not row.get("sha256") or path.stat().st_mtime < old:
            drop(path)
            continue
        numbers = row.get("numbers") or {}
        try:
            trouble = sum(float(numbers.get(name) or 0) for name in ("touching", "giant", "tiny", "outside", "lost"))
        except (TypeError, ValueError):
            drop(path)
            continue
        found.append({**ledger.page_of(row), "mark": path, "order": (-trouble, -path.stat().st_mtime)})
    found.sort(key=lambda page: page["order"])
    watched = patrol.is_watched({page["item"] for page in found})
    for page in found:
        if page["item"] not in watched:
            drop(page["mark"])
    return [page for page in found if page["item"] in watched]


def drop(path: Path) -> None:
    for one in (path, path.with_suffix(".jpg")):
        one.unlink(missing_ok=True)


def known_looks(reader: str) -> set[str]:
    for old in ledger.HOME.glob("looked-*.txt"):
        if old.stem != f"looked-{reader}":
            old.unlink()
    path = ledger.HOME / f"looked-{reader}.txt"
    return set(path.read_text("utf-8").split()) if path.is_file() else set()


def remember(reader: str, keys: list[str]) -> None:
    with (ledger.HOME / f"looked-{reader}.txt").open("a", encoding="utf-8") as file:
        file.write("".join(f"{key}\n" for key in keys))


def doubts() -> list[dict[str, Any]]:
    found = [ledger.read(path, {}) for path in (ledger.HOME / "doubts").glob("*.json")]
    return sorted((one for one in found if one.get("key")), key=lambda one: (-one["harm"], one["at"]))


def doubt(page: dict[str, Any], look: dict[str, Any], form: str, reader: str, picture: Path, is_device: bool) -> None:
    key = ledger.key_of(page, reader, str(is_device))
    folder = ledger.HOME / "doubts"
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(picture, folder / f"{key}.jpg")
    ledger.write(folder / f"{key}.json", {"key": key, "page": ledger.page_of(page), **look, "form": form, "reader": reader, "device": is_device, "at": ledger.stamp()})


def form_of(page: dict[str, Any], picture: Path) -> str:
    source = ledger.read(picture.with_suffix(".json"), {}).get("source", {})
    return "epub" if page.get("extension") == "epub" else FORMS[bool(source.get("isTyped", True))]


def look() -> str:
    reader = release.reader_of(release.live_tree())
    if ledger.spent(ledger.today(), "eye") >= DAILY["eye"]:
        return "the eye has seen enough today"
    seen, pages, chosen = known_looks(reader), [], []
    for page in reported():
        if ledger.key_of(page) in seen or any(ledger.key_of(page) == ledger.key_of(one) for one in pages):
            drop(page["mark"])
        elif len(pages) < MOST_READ:
            pages.append(page)
    has_work = len(doubts()) >= ENOUGH_DOUBTS or len(ledger.cases(ledger.OPEN)) >= ENOUGH_CASES
    if not has_work and sum(row.get("pages", 0) for row in ledger.runs(ledger.today(), "patrol")) < DAILY["patrol"]:
        chosen = [page for page in patrol.choose(MOST_PATROLLED) if ledger.key_of(page) not in seen]
        pages += chosen
    if not pages:
        return "nothing to look at"
    began = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="look-", ignore_cleanup_errors=True) as name:
        folder = Path(name)
        made = darkroom.develop_many(release.live_tree(), pages, folder)
        if len(made) >= SURE_PAGES and not any(one["numbers"] for one in made):
            raise darkroom.Unseen(f"no page opens: {made[0]['errors'][:1]}")
        shots = [(at, folder / f"{at}.jpg", False) for at, one in enumerate(made) if one["numbers"]]
        shots += [(at, page["mark"].with_suffix(".jpg"), True) for at, page in enumerate(pages) if page.get("mark") and page["mark"].with_suffix(".jpg").is_file()]
        looks = eye.look_all([picture for _, picture, _ in shots], [pages[at]["layout"] for at, _, _ in shots])
        broken_at = {at for (at, _, is_device), said in zip(shots, looks) if said and said["broken"] and not is_device}
        for (at, picture, is_device), said in zip(shots, looks):
            if said and said["broken"] and not (is_device and at in broken_at):
                doubt(pages[at] | {"page": made[at].get("page") or pages[at]["page"]}, said, form_of(pages[at], folder / f"{at}.jpg"), reader, picture, is_device)
    if None in looks:
        ledger.log("patrol", ok=False, pages=len(pages), seconds=time.monotonic() - began)
        return "the eye did not answer"
    patrol.visited(chosen)
    remember(reader, [ledger.key_of(page) for page in pages])
    for page in pages:
        if page.get("mark"):
            drop(page["mark"])
    ledger.log("patrol", pages=len(pages), seconds=time.monotonic() - began, opened=len([one for one in made if one["numbers"]]), doubts=sum(bool(one and one["broken"]) for one in looks))
    return f"{len(pages)} pages"


def confirm() -> str:
    watched = patrol.is_watched({one["page"]["item"] for one in doubts()})
    made = 0
    for one in doubts():
        paper, picture = ledger.HOME / "doubts" / f"{one['key']}.json", ledger.HOME / "doubts" / f"{one['key']}.jpg"
        if one["page"]["item"] not in watched or not picture.is_file():
            drop(paper)
            continue
        if made >= JUDGED_AT_ONCE or done_today("judge") >= DAILY["judge"] or not has_money(judge.BUDGET):
            break
        verdict = judge.confirm(picture, one["page"]["layout"])
        made += 1
        if verdict["broken"]:
            case = ledger.open_case(one["page"], {**verdict, "harm": one["harm"]}, "device" if one["device"] else one["form"], one["reader"], picture)
            if one["device"]:
                ledger.move(case, ledger.STUCK, "only a device shows it")
        else:
            ledger.label(one["page"], False, "judge", picture)
        drop(paper)
    return f"{made} judged"


def recheck(case: dict[str, Any], reader: str) -> None:
    watched = patrol.is_watched({page["item"] for page in case["pages"]})
    pages = [page for page in case["pages"] if page["item"] in watched]
    left = []
    with tempfile.TemporaryDirectory(prefix="again-", ignore_cleanup_errors=True) as name:
        made = darkroom.develop_many(release.live_tree(), pages, Path(name)) if pages else []
        for at, page in enumerate(pages):
            if not made[at]["numbers"]:
                left.append(page)
                continue
            picture, shot = Path(name) / f"{at}.jpg", ledger.folder_of(case) / page["shot"]
            if eye.look(picture, layout=page["layout"])["broken"] and (case["state"] != ledger.MERGED or judge.confirm(picture, page["layout"], case["id"])["broken"]):
                shutil.copyfile(picture, shot)
                left.append(page)
            else:
                ledger.label(page, True, "judge", shot, page["why"])
                ledger.label(page, False, "healed", picture)
    case.update(reader=reader, pages=left)
    if not left:
        ledger.move(case, ledger.CLOSED, "no page of it is broken now")
    elif case["state"] == ledger.MERGED:
        case.update(tries=case["tries"] if len(left) == len(pages) else 0, pull=0)
        ledger.move(case, ledger.OPEN, f"{len(left)} of {len(pages)} pages are still broken")
    else:
        ledger.save(case)


def follow() -> str:
    tool, reader, said = repair.issue_tool(), release.reader_of(release.live_tree()), []
    for case in ledger.cases(ledger.PROPOSED):
        pull = json.loads(tool.gh("pr", "view", str(case["pull"]), "-R", tool.REPO, "--json", "state,mergeCommit"))
        if pull["state"] == "MERGED":
            case["merged"] = pull["mergeCommit"]["oid"]
            ledger.move(case, ledger.MERGED, "merged")
        elif pull["state"] == "CLOSED":
            case["pull"] = 0
            ledger.move(case, ledger.OPEN, "the pull request was closed")
        said.append(case["id"])
    for case in ledger.cases(ledger.MERGED):
        if release.is_live(case["merged"]):
            recheck(case, reader)
            said.append(case["id"])
    old = [case for case in ledger.cases(ledger.OPEN, ledger.STUCK) if case["reader"] != reader and case["kind"][1] != "device"]
    for case in old[:2]:
        recheck(case, reader)
        said.append(case["id"])
    return ", ".join(said) or "nothing to follow"


def mend() -> str:
    if ledger.cases(ledger.PROPOSED, ledger.MERGED):
        return "a repair is on its way"
    if done_today("repair") >= DAILY["repair"] or not has_money(repair.BUDGET * repair.ROUNDS):
        return "enough repairs for now"
    if any(not row["ok"] for row in ledger.runs(ledger.ago(hours=RETRY_HOURS), "repair")):
        return "the last repair could not run, later again"
    ready = [case for case in ledger.cases(ledger.OPEN) if case["tried"] < ledger.stamp(ledger.ago(hours=REST_HOURS))]
    if not ready:
        return "no case is ready"
    case = min(ready, key=lambda one: (one["tries"], -len(one["pages"]), -max(page["harm"] for page in one["pages"]), one["opened"]))
    began = time.monotonic()
    case.update(tries=case["tries"] + 1, tried=ledger.stamp())
    ledger.save(case)
    try:
        made = repair.mend(case)
    except Exception as trouble:
        case.update(tries=case["tries"] - 1, tried="")
        ledger.save(case)
        ledger.log("repair", case["id"], ok=False, seconds=time.monotonic() - began, trouble=f"{type(trouble).__name__}: {trouble}"[:400])
        return "the repair could not run"
    case["cost"] += made["cost"]
    ledger.log("repair", case["id"], paid=made["cost"], seconds=time.monotonic() - began, passed=made["passed"], rounds=made["rounds"], healed=len(made["healed"]), playbook=coach.version("playbook"))
    if made["pull"]:
        case["pull"] = made["pull"]
        ledger.move(case, ledger.PROPOSED, f"pull request {made['pull']}")
    elif case["tries"] >= TRIES:
        ledger.move(case, ledger.STUCK, made["why"][:1500])
    else:
        ledger.move(case, ledger.OPEN, made["why"][:1500])
    return f"{case['id']}: {case['state']}"


def learn() -> str:
    if ledger.runs(ledger.ago(days=COACH_DAYS), "coach") or not has_money(coach.BUDGET * 2 + repair.BUDGET * repair.ROUNDS):
        return "not this week"
    return coach.run()


def tell() -> str:
    waiting = ledger.cases(ledger.STUCK)
    if not waiting or ledger.runs(ledger.ago(days=7), "notice"):
        return "no news"
    notices = repair.issue_tool().base.STATE_DIR / "notices"
    ledger.write(notices / "page-police.json", {"text": f"{len(waiting)} damaged pages need Claude\nThe page police could not repair them. Say to Claude: work on the cases of the page police."})
    ledger.log("notice", waiting=len(waiting))
    return "told"


def work() -> dict[str, str]:
    said: dict[str, str] = {}
    with ledger.lock() as is_mine:
        if not is_mine:
            return {"work": "another one is at work"}
        for stage in (follow, look, confirm, mend, learn, tell):
            if ledger.is_stopped():
                said[stage.__name__] = "stopped"
                break
            try:
                said[stage.__name__] = stage() if stage not in (look, confirm, mend) or traffic.may_run(darkroom.library_data(), traffic.BETTER) else "waits for a calmer hour"
            except Exception as trouble:
                said[stage.__name__] = f"{type(trouble).__name__}: {trouble}"[:300]
                ledger.log("trouble", ok=False, stage=stage.__name__, trouble=said[stage.__name__])
        ledger.tidy()
        ledger.write(ledger.HOME / "last.json", {"at": ledger.stamp(), **said})
    return said


def report(item: str, page: int, to: str, shape: str) -> str:
    with patrol.closing(patrol.library()) as library:
        found = library.execute("SELECT f.sha256, f.extension FROM item_files f WHERE f.item_id=?", (item,)).fetchone()
    if not found or item not in patrol.is_watched({item}):
        return "This book is not watched."
    asked = {"item": item, "sha256": found[0], "extension": found[1], "page": page, "to": to, "layout": "place", "shape": shape}
    with tempfile.TemporaryDirectory(prefix="report-", ignore_cleanup_errors=True) as name:
        picture = Path(name) / "page.jpg"
        made = darkroom.develop(release.live_tree(), asked, picture)
        if not made["numbers"]:
            return f"The page does not open: {made['errors'][:2]}"
        verdict = judge.confirm(picture, asked["layout"])
        if not verdict["broken"]:
            kept = ledger.HOME / "last-report.jpg"
            shutil.copyfile(picture, kept)
            return f"The judge sees no damage: {verdict['why']} The picture is {kept}."
        case = ledger.open_case(asked, {**verdict, "harm": 3}, form_of(asked, picture), release.reader_of(release.live_tree()), picture)
    return f"Case {case['id']}: {verdict['why']}"


def status() -> str:
    month, day = ledger.ago(days=30), ledger.today()
    looks = ledger.runs(month, "eye")
    lines = [f"{'STOPPED' if ledger.is_stopped() else 'at work'}, last run {ledger.read(ledger.HOME / 'last.json', {}).get('at', 'never')}"]
    lines.append(f"looked at {len(looks)} pictures in 30 days, {sum(bool(row.get('broken')) for row in looks)} in doubt, {len(doubts())} wait for the judge")
    lines.append("cases: " + ", ".join(f"{len(ledger.cases(state))} {state}" for state in ledger.STATES))
    lines += [f"  {case['id']} {case['state']}: {case['kind'][0]}, {case['kind'][1]}, {len(case['pages'])} pages, {case['tries']} tries, ${case['cost']:.2f}" + (f", pull request {case['pull']}" if case["pull"] else "") for case in ledger.cases(ledger.OPEN, ledger.PROPOSED, ledger.MERGED, ledger.STUCK)]
    lines.append(f"cost today ${ledger.spent(day):.2f}, in 30 days ${ledger.spent(month):.2f}")
    lines += [f"  trouble {row['at']}: {row.get('stage', '')} {row.get('trouble', '')}" for row in ledger.runs(ledger.ago(days=2), "trouble")[-3:]]
    return "\n".join([*lines, coach.report()])


def show(name: str) -> str:
    case = next((case for case in ledger.cases() if case["id"] == name), None)
    return json.dumps({**case, "folder": str(ledger.folder_of(case)), "work": str(ledger.HOME / "work" / name)}, ensure_ascii=False, indent=1) if case else "There is no such case."


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The page police: it finds damaged translated pages and repairs the reader.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("work", "status", "stop", "start"):
        commands.add_parser(name)
    commands.add_parser("show").add_argument("case")
    commands.add_parser("back").add_argument("text", choices=coach.TEXTS)
    told = commands.add_parser("report")
    told.add_argument("item")
    told.add_argument("page", type=int)
    told.add_argument("to")
    told.add_argument("--shape", choices=("desk", "phone"), default="desk")
    given = parser.parse_args(arguments)
    calm()
    if given.command == "work":
        print(json.dumps(work(), ensure_ascii=False, indent=1))
    elif given.command == "status":
        print(status())
    elif given.command == "show":
        print(show(given.case))
    elif given.command == "report":
        print(report(given.item, given.page, given.to, given.shape))
    elif given.command == "back":
        print(coach.back(given.text))
    elif given.command == "stop":
        (ledger.HOME / "STOP").write_text(ledger.stamp(), "utf-8")
        print("The page police stops now. A repair that runs ends without a pull request.")
    else:
        (ledger.HOME / "STOP").unlink(missing_ok=True)
        print("The page police is at work again.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
