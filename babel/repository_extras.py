from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any, Callable, Iterable

from repository_commands import Commands, Trouble

LEAST_CALLS_LEFT = 1000
FILE_SECONDS = 4 * 3600
RESERVED = re.compile(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?")


class Later(Exception):
    pass


def leave_calls(commands: Commands) -> None:
    if commands.left is not None and commands.left < LEAST_CALLS_LEFT:
        raise Later


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = path.with_name(path.name + ".part")
    fresh.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(fresh, path)


def read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def merged(known: list[dict], fresh: Iterable[dict]) -> list[dict]:
    entries = {entry["id"]: entry for entry in known}
    entries.update((entry["id"], entry) for entry in fresh)
    return [entries[number] for number in sorted(entries)]


def number_in(address: str) -> int:
    return int(address.rsplit("/", 1)[1])


def recent(commands: Commands, path: str, since: str) -> list[dict]:
    found = []
    try:
        for entry in commands.pages(path):
            if since and entry["updated_at"] < since:
                break
            found.append(entry)
            if len(found) % 100 == 0:
                leave_calls(commands)
    except Trouble as trouble:
        if trouble.code != "not_found":
            raise
    return found


def save_talk(commands: Commands, base: str, folder: Path, since: str) -> tuple[int, int]:
    later = f"&since={since}" if since else ""
    order = "sort=updated&direction=desc"
    issues = recent(commands, f"{base}/issues?state=all&{order}{later}", since)
    pulls = recent(commands, f"{base}/pulls?state=all&{order}", since)
    said = recent(commands, f"{base}/issues/comments?{order}{later}", since)
    remarks = recent(commands, f"{base}/pulls/comments?{order}{later}", since)
    changes: dict[tuple[str, int], dict[str, Any]] = {}
    numbers = {entry["number"] for entry in pulls} | {entry["number"] for entry in issues if entry.get("pull_request")}
    known_pulls = {int(path.stem) for path in (folder / "pulls").glob("*.json") if path.stem.isdigit()}

    def of(number: int) -> dict[str, Any]:
        return changes.setdefault(("pulls" if number in numbers or number in known_pulls else "issues", number), {"comments": [], "remarks": [], "reviews": []})

    for entry in issues:
        of(entry["number"])["issue"] = entry
    for entry in pulls:
        of(entry["number"])["pull"] = entry
    for entry in said:
        of(number_in(entry["issue_url"]))["comments"].append(entry)
    for entry in remarks:
        of(number_in(entry["pull_request_url"]))["remarks"].append(entry)
    for number in sorted(numbers):
        leave_calls(commands)
        of(number)["reviews"] = list(commands.pages(f"{base}/pulls/{number}/reviews"))
    for (kind, number), change in changes.items():
        path = folder / kind / f"{number}.json"
        known = read_json(path)
        lists = {name: merged(known.get(name, []), change[name]) for name in ("comments", "remarks", "reviews")}
        write_json(path, {**known, **{name: value for name, value in change.items() if name in ("issue", "pull")}, **lists})
    return tuple(sum(1 for path in (folder / kind).glob("*.json")) for kind in ("issues", "pulls"))


def file_name(asset: dict[str, Any]) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(asset["name"])).strip(". ") or str(asset["id"])
    return f"_{name}" if RESERVED.fullmatch(name) else name


def is_whole(path: Path, asset: dict[str, Any]) -> bool:
    return path.is_file() and path.stat().st_size == asset["size"]


def fits_digest(path: Path, asset: dict[str, Any]) -> bool:
    kind, _, wanted = str(asset.get("digest") or "").partition(":")
    if kind != "sha256":
        return True
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == wanted


def chosen_releases(releases: list[dict[str, Any]], rule: str) -> list[dict[str, Any]]:
    published = sorted((entry for entry in releases if not entry.get("draft")), key=lambda entry: entry.get("published_at") or entry["created_at"], reverse=True)
    if rule == "all":
        return published
    if rule == "none" or not published:
        return []
    return [next((entry for entry in published if not entry.get("prerelease")), published[0])]


def save_releases(commands: Commands, base: str, folder: Path, rule: str, make_room: Callable[[int], None], beat: Callable[[], None]) -> int:
    releases = list(commands.pages(f"{base}/releases"))
    place = folder / "releases"
    for release in releases:
        write_json(place / str(release["id"]) / "release.json", release)
    chosen = chosen_releases(releases, rule)
    for release in chosen:
        for asset in release["assets"]:
            target = place / str(release["id"]) / "files" / file_name(asset)
            if is_whole(target, asset):
                continue
            beat()
            make_room(asset["size"])
            target.parent.mkdir(parents=True, exist_ok=True)
            fresh = target.with_name(target.name + ".part")
            try:
                commands.save(f"{base}/releases/assets/{asset['id']}", fresh, FILE_SECONDS)
                if not is_whole(fresh, asset) or not fits_digest(fresh, asset):
                    raise Trouble("offline", "a release file did not arrive whole")
                os.replace(fresh, target)
            finally:
                fresh.unlink(missing_ok=True)
    if rule == "latest" and chosen:
        for release in releases:
            if release is not chosen[0]:
                shutil.rmtree(place / str(release["id"]) / "files", ignore_errors=True)
    return sum(1 for _ in place.glob("*/release.json"))
