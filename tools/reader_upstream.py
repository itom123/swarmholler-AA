#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import re
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, NamedTuple

ROOT = Path(__file__).resolve().parent.parent
for place in (ROOT, ROOT / "babel"):
    if str(place) not in sys.path:
        sys.path.append(str(place))
import reader_engine as engine  # noqa: E402

UPSTREAM = "proclus381/folio"
PIN_FILE = "babel/reader_engine.py"
CHECK_SECONDS = 6 * 3600
REST_SECONDS = 24 * 3600
LONGEST_SECONDS = 7 * 24 * 3600
STUCK_SECONDS = 30 * 24 * 3600
LOOKUP = "https://data.jsdelivr.com/v1/lookup/hash/"
LIBRARIES = ("three", "pdfjs-dist", "pdf-lib")
OPEN_LICENCES = ("MIT", "MIT-0", "BSD-2-Clause", "BSD-3-Clause", "Apache-2.0", "ISC", "0BSD", "Unlicense", "CC0-1.0", "Zlib", "BSL-1.0", "GPL-3.0")
CODE = (".js", ".mjs", ".cjs", ".html", ".wasm")
LONG_LINES = 400
SMALL_FILE = 4000
REMEMBERED = 20

RISKS = {
    "reaches the page around it": (
        r"\b(?:window|self|globalThis)\s*\??\.\s*(?:parent|top|opener|frames)\b"
        r"|(?<![\w.$'\"-])(?:parent|top)\s*\??\.\s*(?:document|location|postMessage|fetch|window|frames|localStorage|indexedDB|eval|Function|history|navigator)\b"
        r"|\b(?:frameElement|defaultView|contentWindow|contentDocument|libraryReader)\b|(?<![\w.$'\"-])opener\b(?!['\"-])"
    ),
    "hides what it uses": (
        r"\b(?:window|self|globalThis|document|navigator)\s*(?:\?\.\s*)?\[|\b(?:parent|top)\s*(?:\?\.\s*)?\[\s*['\"`]"
        r"|\bReflect\s*\.\s*(?:get|apply|construct)\b"
    ),
    "reads the sign-in or the library": r"\bcookie(?:Store)?\b|['\"`](?:\.{0,2}/)*api/v\d|\bbabel_|X-CSRF",
    "opens other connections": r"\b(?:XMLHttpRequest|WebSocket|WebTransport|EventSource|RTCPeerConnection|sendBeacon|BroadcastChannel|SharedWorker|importScripts)\b",
    "runs text as code": r"\beval\b|(?<![\w.$])Function\s*\(|\.\s*constructor\s*(?:\(|\.|\[)|\bset(?:Timeout|Interval)\s*\(\s*['\"`]",
    "leaves the page": r"\bwindow\s*\.\s*open\b|\blocation\s*\.\s*(?:assign|replace)\s*\(|\blocation(?:\s*\.\s*href)?\s*=(?!=|\s*\d)|\.\s*submit\s*\(",
    "adds scripts or frames": r"createElement(?:NS)?\s*\([^)]*['\"`](?:script|iframe|object|embed|frame|base|form)['\"`]|<(?:script|iframe|object|embed|base)\b",
}
RISK = {reason: re.compile(pattern) for reason, pattern in RISKS.items()}
WORD = re.compile(r"[A-Za-z_$][\w$]*(?:-[\w$]+)*")
TAG = re.compile(r"""<(button|input|select|textarea|a|summary)\b((?:[^<>"'`]|"[^"]*"|'[^']*'|\$\{[^}]*\})*)>?""", re.S)
SELECTED = re.compile(r"""[#.]([A-Za-z][\w-]*)|\[(data-[\w-]+)(?:=["']([\w-]+)["'])?\]""")
TAKEN = re.compile(r"""^import\s*(?:\{([^}]*)\}|\*\s*as\s+(\w+))\s*from\s*['"](?:\.\.)?/((?:js|vendor)/[\w./-]+?)(?:\?engine)?['"]""", re.M)
LOADED = re.compile(r"""\b(?:fetch\(|new URL\(|import\(?)\s*['"](?:\.\.)?/((?:js|vendor|assets)/[\w./-]+?)(?:\?engine)?['"]""")
ASKED = re.compile(r"""\bgetElementById\(\s*['"]([\w-]+)['"]|\bquerySelector(?:All)?\(\s*(['"`])(.*?)\2""")
OBJECTS = "app|made|reader|ui|shelf|stage|titles|renderer|palette|lighting|lamps|light|roomLight|Book\\.prototype|Numbers\\.prototype|Painter\\.prototype"
MEMBER = re.compile(rf"(?<![\w.$])(?:{OBJECTS})((?:\??\.[A-Za-z_]\w*)+)")
APART = re.compile(rf"\{{([\w\s,:=]*)\}}\s*=\s*(?:{OBJECTS})\b")
OUR_OWN = {
    "data-again", "data-alone", "data-away", "data-busy", "data-choice", "data-cut", "data-deep", "data-drawn", "data-elsewhere", "data-erasing", "data-first", "data-form", "data-forms", "data-glows", "data-glass-highlight", "data-glass-host", "data-glass-moving",
    "data-glass-ready", "data-growing", "data-held", "data-hint", "data-ink", "data-leaving", "data-lens", "data-level", "data-list", "data-lit", "data-lost", "data-new", "data-ours", "data-part", "data-prints", "data-script", "data-sign", "data-stay",
    "data-aside", "data-at", "data-came", "data-switch", "data-tone", "data-turning", "data-value", "data-way", "data-words", "absolute", "badge", "behind", "chosen", "comeBack", "credit", "deed", "dock", "door", "doors", "f-beyond", "f-own", "f-pile", "facts", "film", "fringe", "from-tablet", "halo", "isElsewhere", "isLooking", "isOriginal", "lamp", "lamplight", "onward", "sleeve", "sleeves",
    "library", "link-mark", "marks", "name-card", "offerStrip", "orb", "panel-back", "pointer-events-none", "print", "pulse", "edition", "eraseTab", "filmTabs", "inHand", "onDark", "swaps", "swaps-rest", "rb-strip", "rb-tablet", "rb-translate", "rb-xray", "seat", "showEdge", "tabBoxes", "tablet", "tablet-slip",
    "tabletPages", "ties", "xray",
}


class Pin(NamedTuple):
    commit: str
    content: str


class Findings(NamedTuple):
    refused: list[str]
    lost: list[str]
    added: list[str]
    licence: str = ""


def short(commit: str) -> str:
    return commit[:12]


def pin_of(source: str) -> Pin:
    commit, content = (re.search(rf'^{name} = "([0-9a-f]+)"$', source, re.M) for name in ("COMMIT", "CONTENT"))
    if not commit or not content:
        raise RuntimeError("the version of the reader's engine was not found")
    return Pin(commit[1], content[1])


def repin(source: str, pin: Pin) -> str:
    old = pin_of(source)
    return source.replace(f'COMMIT = "{old.commit}"', f'COMMIT = "{pin.commit}"', 1).replace(f'CONTENT = "{old.content}"', f'CONTENT = "{pin.content}"', 1)


def choose(memory: dict[str, Any], pinned: str, tip: str, now: float) -> str | None:
    if memory.get("from") != pinned:
        memory.update({"from": pinned, "behind": now})
        memory.pop("told", None)
    if tip == pinned:
        memory.update(behind=now, seen={})
        return None
    seen: dict[str, float] = memory.setdefault("seen", {})
    seen.setdefault(tip, now)
    memory["seen"] = dict(list(seen.items())[-REMEMBERED:])
    refused = memory.get("refused", {})
    rested = [commit for commit, first in memory["seen"].items() if now - first >= REST_SECONDS and commit != pinned and short(commit) not in refused]
    if tip in rested:
        return tip
    return max(rested, key=memory["seen"].__getitem__) if rested and now - memory["behind"] >= LONGEST_SECONDS else None


def refuse(memory: dict[str, Any], commit: str, reason: str) -> bool:
    before = memory.get("refused", {})
    memory["refused"] = dict([*before.items(), (short(commit), reason)][-REMEMBERED:])
    return reason not in before.values()


def stuck(memory: dict[str, Any], now: float) -> bool:
    if memory.get("told") or not memory.get("seen") or now - memory.get("behind", now) < STUCK_SECONDS:
        return False
    memory["told"] = True
    return True


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def files(folder: Path, endings: tuple[str, ...], libraries: bool = False) -> Iterator[tuple[str, Path]]:
    for path in sorted(folder.rglob("*")):
        name = path.relative_to(folder).as_posix()
        if path.suffix in endings and path.is_file() and name.startswith("vendor/") == libraries:
            yield name, path


def words(folder: Path) -> set[str]:
    found = set()
    for libraries in (False, True):
        for _, path in files(folder, (".js", ".mjs", ".css", ".html"), libraries):
            found.update(WORD.findall(read(path)))
    return found


def names_in(selectors: str) -> set[str]:
    return {name for match in SELECTED.finditer(selectors) if match[2] not in OUR_OWN for name in match.groups() if name} - OUR_OWN


def listed(names: str) -> list[str]:
    return [name for part in names.split(",") if (name := re.split(r"\s+as\s+|[:=]", part)[0].strip())]


def allowed(ours: Path) -> tuple[list[str], list[str]]:
    source = read(ours / "parts.js")
    places = re.search(r"PARTS = \[(.*?)\]", source, re.S)
    controls = re.search(r"CONTROLS = list\(`(.*?)`\)", source, re.S)
    if not places or not controls:
        raise RuntimeError("the list of allowed controls was not found")
    return re.findall(r"'([\w-]+)'", places[1]), controls[1].split("\n")


def needed(ours: Path) -> set[str]:
    places, controls = allowed(ours)
    look = re.sub(r"\{[^{}]*\}", " ", read(ours / "skin.css"))
    source = "\n".join(read(path) for path in ours.glob("*.js"))
    members = {name for match in MEMBER.finditer(source) for name in re.findall(r"\w+", match[1])}
    members |= {name for match in APART.finditer(source) for name in listed(match[1])}
    asked = [f"#{match[1]}" if match[1] else match[3] for match in ASKED.finditer(source)]
    return {*(set(places) - OUR_OWN), *names_in("\n".join([*controls, *asked])), *names_in(look), *(members - OUR_OWN)}


def taken(source: str) -> Iterator[tuple[str, list[str]]]:
    for names, whole, path in TAKEN.findall(source):
        yield path, re.findall(rf"(?<![\w.$]){whole}\.(\w+)", source) if whole else listed(names)
    for path in LOADED.findall(source):
        yield path, []


def missing(folder: Path, ours: Path) -> list[str]:
    gone = sorted(needed(ours) - words(folder))
    for path in sorted([*ours.glob("*.js"), *(ours.parent / "press").glob("*.js")]):
        for name, wanted in taken(read(path)):
            if not (folder / name).is_file():
                gone.append(name)
                continue
            here = set(WORD.findall(read(folder / name)))
            gone += [f"{one} in {name}" for one in wanted if one not in here]
    return list(dict.fromkeys(gone))


def controls(folder: Path) -> set[str]:
    found = set()
    for _, path in files(folder, (".js", ".html")):
        for match in TAG.finditer(read(path)):
            tag, details = match.groups()
            name = re.search(r'(?<![\w-])id="([\w-]+)"', details)
            data = [(key, value) for key, value in re.findall(r'\bdata-([\w-]+)="([^"]*)"', details) if key not in ("i", "n", "kind")]
            look = re.search(r'(?<![\w-])class="([\w -]+)"', details)
            if name:
                found.add("#" + name[1])
            elif data:
                key, value = data[0]
                found.add(f'[data-{key}="{value}"]' if key in ("act", "tab") and re.fullmatch(r"[\w-]+", value) else f"[data-{key}]")
            elif look:
                found.add(tag + "".join("." + part for part in look[1].split()))
    return found


def risks(folder: Path) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for name, path in files(folder, CODE):
        text = "" if path.suffix == ".wasm" else read(path)
        for reason, pattern in RISK.items():
            if name == "index.html" and reason == "adds scripts or frames":
                continue
            for match in pattern.finditer(text):
                found.setdefault(f"{reason}: {' '.join(match[0].split())}", set()).add(name)
        lines = text.count("\n") + 1
        if path.suffix == ".wasm" or len(text) > SMALL_FILE and len(text) / lines > LONG_LINES:
            found.setdefault("has code that nobody can read", set()).add(name)
    return found


def published(digest: str) -> dict[str, str] | None:
    request = urllib.request.Request(LOOKUP + digest, headers={"User-Agent": "library-reader"})
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:
            return json.load(answer)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise


def digest_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def unknown_libraries(old: Path, new: Path, look_up: Callable[[str], dict[str, str] | None]) -> list[str]:
    found = []
    for name, path in files(new, CODE, libraries=True):
        before = old / name
        if before.is_file() and digest_of(before) == digest_of(path):
            continue
        origin = look_up(digest_of(path)) or {}
        if origin.get("type") != "npm" or origin.get("name") not in LIBRARIES:
            found.append(f"brings a library file that is not an official release: {name}")
    return found


def licence_text(folder: Path) -> str:
    return "\n".join(read(path) for path in sorted(folder.iterdir()) if path.is_file() and re.match(r"(?i)(licen[cs]e|copying|unlicen[cs]e)", path.name))


def compare(old: Path, new: Path, ours: Path, licence: str = "", look_up: Callable[[str], dict[str, str] | None] = published) -> Findings:
    before = risks(old)
    refused = [f"{what} ({', '.join(sorted(where)[:3])})" for what, where in sorted(risks(new).items()) if what not in before]
    refused += unknown_libraries(old, new, look_up)
    if licence_text(old) == licence_text(new):
        licence = ""
    elif licence not in OPEN_LICENCES:
        refused.append(f"has other licence terms: {licence or 'read them in its folder'}")
    lost = missing(new, ours)
    in_use = needed(ours)
    lost += sorted((words(old) - words(new)) & in_use - set(lost))
    known = {" ".join(control.split()) for control in allowed(ours)[1]}
    return Findings(refused, lost, sorted(controls(new) - controls(old) - known), "" if refused else licence)


def blob_id(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def altered(folder: Path, tree: Iterable[dict[str, str]]) -> list[str]:
    expected = {row["path"]: row["sha"] for row in tree if row["type"] == "blob" and engine.wanted(row["path"])}
    here = {path.relative_to(folder).as_posix(): blob_id(path.read_bytes()) for path in folder.rglob("*") if path.is_file()}
    return sorted(name for name in expected.keys() | here.keys() if expected.get(name) != here.get(name))


def bring(folder: Path, commit: str) -> tuple[Path, Path]:
    archive, unpacked = folder / f"{short(commit)}.zip", folder / short(commit)
    engine.fetch(archive, commit)
    engine.unpack(archive, unpacked)
    return archive, unpacked


def describe(old: Pin, new: Pin, titles: list[str], findings: Findings) -> str:
    plain = [" ".join(title.replace("`", "'").split())[:200] for title in titles]
    lines = [f"The reader goes from Folio `{old.commit[:7]}` to [`{new.commit[:7]}`](https://github.com/{UPSTREAM}/compare/{short(old.commit)}...{short(new.commit)}).", ""]
    lines += [f"- `{title}`" for title in plain[-30:]] or ["- no commit titles"]
    if findings.added:
        lines += ["", "**New controls stay hidden** until `babel/reader/parts.js` allows them: " + ", ".join(f"`{name}`" for name in findings.added[:40]) + "."]
    if findings.lost:
        lines += ["", "**Names that our files use and that Folio no longer has:** " + ", ".join(f"`{name}`" for name in findings.lost[:40]) + "."]
    if findings.licence:
        lines += ["", f"**Folio now has a licence:** {findings.licence}."]
    lines += [
        "", "Each file equals the commit. The code uses no browser feature that the reader does not allow, and each bundled library is an official release.",
        "", "If CI fails: change our files only, and keep our look and our way to use the reader. [docs/READER.md](https://github.com/itom123/swarmholler-AA/blob/main/docs/READER.md#newer-versions-of-folio) has the rules.",
    ]
    return "\n".join(lines)


def main() -> int:
    pin = pin_of(read(ROOT / PIN_FILE))
    with tempfile.TemporaryDirectory(prefix="folio-") as place:
        _, folder = bring(Path(place), pin.commit)
        gone = missing(folder, ROOT / "babel" / "reader")
    print("\n".join(f"not ok - the engine no longer has {name}" for name in gone) or "ok - the engine has every name that our files use")
    return int(bool(gone))


if __name__ == "__main__":
    raise SystemExit(main())
