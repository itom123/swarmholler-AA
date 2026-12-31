from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import IO, Any

ROOT = Path(__file__).resolve().parent.parent
HOME = Path(os.environ.get("SWARMHOLLER_POLICE_DIR") or ROOT.parent / "swarmholler-agent-work" / "police")
OPEN, PROPOSED, MERGED, CLOSED, STUCK = STATES = ("open", "proposed", "merged", "closed", "stuck")
PAGE = ("item", "sha256", "page", "to", "layout", "shape")
MOST_PAGES, MOST_LABELS = 12, 600
KEPT_MONTHS, PROOF_DAYS = 13, 3


def now() -> datetime:
    return datetime.now(timezone.utc)


def stamp(at: datetime | None = None) -> str:
    return (at or now()).strftime("%Y-%m-%dT%H:%M:%SZ")


def ago(**span: float) -> datetime:
    return now() - timedelta(**span)


def today() -> datetime:
    return now().replace(hour=0, minute=0, second=0, microsecond=0)


def read(path: Path, other: Any) -> Any:
    try:
        found = json.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        return other
    except (OSError, ValueError):
        if path.is_file():
            path.replace(path.with_name(f"{path.name}.broken"))
        return other
    return found if isinstance(found, type(other)) else other


def write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as file:
            json.dump(value, file, ensure_ascii=False, indent=1)
        for wait in (0.05, 0.2, 0.8, 0):
            try:
                os.replace(name, path)
                return
            except PermissionError:
                if not wait:
                    raise
                time.sleep(wait)
    finally:
        Path(name).unlink(missing_ok=True)


def page_of(sighting: dict[str, Any]) -> dict[str, Any]:
    return {name: sighting.get(name) for name in PAGE}


def key_of(page: dict[str, Any], *more: str) -> str:
    return hashlib.sha256(json.dumps([*(page.get(name) for name in PAGE[1:]), *more]).encode()).hexdigest()[:16]


def log(act: str, case: str = "", ok: bool = True, cost: float = 0.0, seconds: float = 0.0, **detail: Any) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    row = {"at": stamp(), "act": act, "case": case, "ok": ok, "cost": round(cost, 6), "seconds": round(seconds, 1), **detail}
    with (HOME / f"runs-{now():%Y-%m}.jsonl").open("a", encoding="utf-8", newline="\n") as file:
        file.write(json.dumps(row, ensure_ascii=False) + "\n")


def runs(since: datetime, *acts: str) -> list[dict[str, Any]]:
    found, first = [], stamp(since)
    for path in sorted(HOME.glob("runs-*.jsonl")):
        if path.stem[5:] < first[:7]:
            continue
        for line in path.read_text("utf-8", "replace").splitlines():
            try:
                row = json.loads(line)
                if row["at"] >= first and (not acts or row["act"] in acts):
                    found.append(row)
            except (KeyError, TypeError, ValueError):
                continue
    return found


def spent(since: datetime, *acts: str) -> float:
    return sum(float(row.get("cost") or 0) for row in runs(since, *acts))


def text(name: str) -> str:
    own = HOME / f"{name}.md"
    return (own if own.is_file() else Path(__file__).with_name(f"{name}.md")).read_text("utf-8")


def is_stopped() -> bool:
    return (HOME / "STOP").exists()


def hold(file: IO[bytes]) -> None:
    if os.name == "nt":
        import msvcrt

        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextmanager
def lock() -> Iterator[bool]:
    HOME.mkdir(parents=True, exist_ok=True)
    with (HOME / "worker.lock").open("a+b") as file:
        try:
            hold(file)
            is_mine = True
        except OSError:
            is_mine = False
        yield is_mine


def folder_of(case: dict[str, Any]) -> Path:
    return HOME / "cases" / case["id"]


def save(case: dict[str, Any]) -> None:
    write(folder_of(case) / "case.json", case)


def cases(*states: str) -> list[dict[str, Any]]:
    found = [read(path, {}) for path in sorted((HOME / "cases").glob("*/case.json"))]
    return [case for case in found if case.get("id") and case.get("pages") is not None and (not states or case.get("state") in states)]


def move(case: dict[str, Any], state: str, why: str) -> None:
    if state not in STATES:
        raise ValueError(state)
    case["state"] = state
    case["history"].append({"at": stamp(), "state": state, "why": why})
    save(case)


def open_case(page: dict[str, Any], verdict: dict[str, Any], form: str, reader: str, picture: Path) -> dict[str, Any]:
    kind = [verdict["fault"], form]
    case = next((one for one in cases(OPEN) if one["kind"] == kind and not one["tries"] and len(one["pages"]) < MOST_PAGES), None)
    if case is None:
        name = f"{now():%Y%m%d}-{os.urandom(3).hex()}"
        case = {"id": name, "state": OPEN, "kind": kind, "reader": reader, "opened": stamp(), "tries": 0, "tried": "", "cost": 0.0, "pull": 0, "pages": [], "history": []}
    if not any(page_of(one) == page_of(page) for one in case["pages"]):
        shot = f"{key_of(page)}.jpg"
        folder_of(case).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(picture, folder_of(case) / shot)
        case["pages"].append({**page_of(page), "why": str(verdict.get("why") or "")[:600], "harm": verdict.get("harm", 2), "shot": shot})
    save(case)
    return case


def casebook() -> list[dict[str, Any]]:
    return read(HOME / "casebook.json", [])


def label(page: dict[str, Any], is_broken: bool, by: str, picture: Path, why: str = "") -> None:
    key = key_of(page, str(is_broken))
    kept = [one for one in casebook() if one["key"] != key]
    shot = HOME / "pictures" / f"{key}.jpg"
    shot.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(picture, shot)
    half = "exam" if int(key_of({"sha256": page.get("sha256")})[:2], 16) % 2 else "school"
    kept.append({"key": key, **page_of(page), "broken": is_broken, "by": by, "half": half, "at": stamp(), "why": why[:300]})
    alike = [one for one in kept if one["broken"] == is_broken]
    for old in sorted(alike, key=lambda one: one["at"])[:max(0, len(alike) - MOST_LABELS // 2)]:
        kept.remove(old)
        (HOME / "pictures" / f"{old['key']}.jpg").unlink(missing_ok=True)
    write(HOME / "casebook.json", kept)


def shot_of(entry: dict[str, Any]) -> Path:
    return HOME / "pictures" / f"{entry['key']}.jpg"


def tidy() -> None:
    oldest = stamp(ago(days=31 * KEPT_MONTHS))[:7]
    for path in HOME.glob("runs-*.jsonl"):
        if path.stem[5:] < oldest:
            path.unlink()
    for case in cases(CLOSED):
        if case["history"][-1]["at"] < stamp(ago(days=90)):
            shutil.rmtree(folder_of(case), ignore_errors=True)
            shutil.rmtree(HOME / "work" / case["id"], ignore_errors=True)
    for proofs in (HOME / "work").glob("*-proofs"):
        if proofs.stat().st_mtime < time.time() - PROOF_DAYS * 86400:
            shutil.rmtree(proofs, ignore_errors=True)
