from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unicodedata
from pathlib import Path
from typing import Callable

from lxml import etree

import closed_browser
import cover_make
from closed_browser import Answer, Browser
from ocr_engine import hidden

BRIEF, JURY = (Path(__file__).resolve().parent / name for name in ("jacket-brief.md", "jacket-jury.md"))
MEASURE = Path(__file__).resolve().parent / "press/ink.js"
DESK = "https://jacket.invalid/"
RULES = "default-src 'none'; style-src 'unsafe-inline'; img-src blob:"
SVG = "http://www.w3.org/2000/svg"
WIDE, HIGH = 1000, 1500
SCALE = 2
MOST_DRAFTS = 4
LOAD_SECONDS = 20
ASK_SECONDS = 900
BUDGET_USD = "3"
MOST_BYTES = 60_000
MOST_PARTS = 400
KNOWN = ("PATH", "PATHEXT", "COMSPEC", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "TEMP", "TMP", "LANG")
PARTS = {"svg", "g", "text", "tspan", "rect"}
WAYS = {
    "x", "y", "dx", "dy", "width", "height", "fill", "fill-opacity", "opacity", "stroke", "stroke-width", "stroke-linejoin", "transform", "rotate", "font-family", "font-size", "font-weight", "font-style",
    "font-stretch", "letter-spacing", "word-spacing", "text-anchor", "textLength", "lengthAdjust", "dominant-baseline", "writing-mode", "direction",
}
PLAIN = re.compile(r"[\w\s#.,()%+'\"-]{0,400}")
DRAWN = re.compile(r"<svg\b.*?</svg>", re.S)
AWAY = re.compile(r"(?i)not logged in|/login|usage limit|limit reached|rate.?limit|overloaded|credit balance|api error: (?:401|403|429|5\d\d)")
DRAFT = (
    "The book:\n{book}\n\nWork in this order. 1: What is this book, and what do its readers keep of it? 2: Study the letters of title and author. 3: Find twelve ideas, one line each. "
    "4: Strike out every idea that another designer would also have, that would suit another book, or that needs a caption. 5: Draw the four strongest as complete SVG jackets, as different from each other as possible. "
    "Name the idea of each in one sentence before it."
)
REDRAW = (
    "The book:\n{book}\n\nThis is your jacket:\n\n{jacket}\n\nRead the picture {picture} in this folder. Your jacket has the number {pick} there. The jury chose it. A stranger sees: {sees}\nThe jury asks: {fix}\n\n"
    "The true edges of the ink, in units of the viewBox (0 to 1000 across, 0 to 1500 down):\n{ink}\n\n"
    "Answer with two complete SVG jackets. The first keeps the gesture exactly and makes it perfect: spacing, alignment, edges, colour, legibility at the small size. "
    "The second carries the same idea to its end: simpler, larger, braver, with less on the jacket. Never add an effect. Use the measured edges to calculate the exact coordinates."
)
FINISH = (
    "The book:\n{book}\n\nThis is your jacket:\n\n{jacket}\n\nRead the picture {picture} in this folder. Your jacket has the number {pick} there. The jury asks: {fix}\n\n"
    "The true edges of the ink, in units of the viewBox (0 to 1000 across, 0 to 1500 down):\n{ink}\n\n"
    "Make the final artwork. Change only what makes it better, by exact numbers. Do not make the gesture smaller, safer or richer. Answer with one complete SVG and nothing else."
)
JUDGE = "The title is {title}. The author is {authors}. Read the picture {picture} in this folder. It shows {count} jackets, numbered from the left."


class Unusable(ValueError):
    pass


class Away(RuntimeError):
    pass


def program() -> str | None:
    own = Path.home() / ".local" / "bin" / ("claude.exe" if os.name == "nt" else "claude")
    return shutil.which("claude") or (str(own) if own.is_file() else None)


def letters(text: str) -> set[str]:
    return {letter for letter in unicodedata.normalize("NFKD", text).casefold() if letter.isalnum()}


def cleaned(drawing: str, title: str, authors: list[str]) -> str:
    if len(drawing.encode("utf-8")) > MOST_BYTES or "<!" in drawing:
        raise Unusable("the drawing is too long or has a declaration")
    try:
        root = etree.fromstring(drawing.encode("utf-8"), etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False, remove_comments=True, remove_pis=True))
    except etree.XMLSyntaxError as problem:
        raise Unusable(f"the drawing cannot be read: {problem}") from None
    parts = list(root.iter())
    if len(parts) > MOST_PARTS:
        raise Unusable("the drawing has too many parts")
    for part in parts:
        name = etree.QName(part)
        if name.namespace not in (None, SVG) or name.localname not in PARTS or (part is root) != (name.localname == "svg"):
            raise Unusable(f"<{name.localname}> is not type")
        part.tag = f"{{{SVG}}}{name.localname}"
        for way, value in list(part.attrib.items()):
            if way not in WAYS or part is root:
                del part.attrib[way]
            elif not PLAIN.fullmatch(value) or "url" in value.casefold():
                raise Unusable(f"{way} is {value[:40]!r}")
    grounds = [part for part in parts if part.tag == f"{{{SVG}}}rect"]
    if len(grounds) != 1 or root[0] is not grounds[0] or not re.fullmatch(r"#[0-9a-fA-F]{6}", grounds[0].get("fill", "")):
        raise Unusable("the jacket has not one plain ground")
    fill = grounds[0].get("fill")
    grounds[0].attrib.clear()
    grounds[0].attrib.update({"width": str(WIDE), "height": str(HIGH), "fill": fill})
    root.set("viewBox", f"0 0 {WIDE} {HIGH}")
    told, wanted = letters("".join(root.itertext())), letters(" ".join([title, *authors]))
    if told != wanted:
        raise Unusable(f"the letters are not those of the title and the author: {''.join(sorted(told ^ wanted))[:40]}")
    etree.cleanup_namespaces(root)
    return etree.tostring(root, encoding="unicode")


def _pictured(page: str, width: int, height: int, scale: float) -> bytes:
    def answer(address: str) -> Answer | None:
        return Answer("text/html", page.encode("utf-8"), RULES) if address == DESK else None

    with Browser(closed_browser.program() or "") as browser:
        tab = browser.tab(answer)
        tab.ask("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=scale, mobile=False)
        if not tab.visit(DESK, LOAD_SECONDS):
            raise closed_browser.Trouble("the jacket did not open")
        return base64.b64decode(tab.ask("Page.captureScreenshot", format="png")["data"])


def _page(body: str) -> str:
    return f"<!doctype html><meta charset=utf-8><style>body{{margin:0;background:#dcdde2;font:14px sans-serif}}svg{{display:block;width:100%;height:auto}}.row{{display:flex;gap:24px;padding:24px 24px 0}}.jacket{{overflow:hidden;line-height:0}}</style>{body}"


def sheet(drawings: list[str]) -> bytes:
    rows = "".join(
        f'<div class=row>{"".join(f"<div>{number}<div class=jacket style=width:{width}px>{one}</div></div>" for number, one in enumerate(drawings, 1))}</div>' for width in (420, 150))
    return _pictured(_page(rows), 48 + 444 * max(len(drawings), 2), 960, 1.5)


def ink_of(drawing: str) -> str:
    def answer(address: str) -> Answer | None:
        return Answer("text/html", _page(drawing).encode("utf-8"), RULES) if address == DESK else None

    with Browser(closed_browser.program() or "") as browser:
        tab = browser.tab(answer, scripts=True)
        if not tab.visit(DESK, LOAD_SECONDS):
            raise closed_browser.Trouble("the jacket did not open")
        found = tab.run(MEASURE.read_text(encoding="utf-8"), WIDE, HIGH)
    return "\n".join(f"{one['text']!r}: left {one['left']}, right {one['right']}, top {one['top']}, bottom {one['bottom']}" + (", RUNS OFF THE JACKET" if one["isCut"] else "") for one in found)


def verdict_of(answer: str, count: int) -> dict:
    try:
        said = json.loads(answer[answer.index("{"):answer.rindex("}") + 1])
        pick, fix = said["pick"], said.get("fix") or []
    except (ValueError, KeyError, TypeError):
        raise Unusable(f"the jury gave no verdict: {answer[:200]}") from None
    if type(pick) is not int or not 1 <= pick <= count:
        raise Unusable(f"the jury chose nothing: {answer[:200]}")
    return {"pick": pick, "sees": str(said.get("sees") or "")[:500], "fix": "; ".join(str(one) for one in (fix if isinstance(fix, list) else [fix]))[:1500] or "nothing"}


def finished(drawing: str) -> dict:
    return cover_make.as_pictures(_pictured(_page(f"<div class=jacket>{drawing}</div>"), WIDE, HIGH, SCALE))


class Studio:
    def __init__(self, model: str, beat: Callable[[], None] = lambda: None):
        self.model = model
        self.beat = beat
        self.child: subprocess.Popen | None = None

    def ask(self, folder: Path, text: str, brief: Path = BRIEF) -> str:
        environment = {name: os.environ[name] for name in KNOWN if name in os.environ}
        command = [
            program() or "claude", "-p", "--model", self.model, "--output-format", "json", "--max-budget-usd", BUDGET_USD, "--setting-sources", "project", "--permission-mode", "default",
            "--strict-mcp-config", "--tools", "Read", "--no-session-persistence", "--system-prompt-file", str(brief), "--effort", "high",
        ]
        until = time.monotonic() + ASK_SECONDS
        self.child = subprocess.Popen(command, cwd=folder, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=hidden())
        try:
            given = text.encode("utf-8")
            while True:
                self.beat()
                try:
                    said, trouble = self.child.communicate(given, timeout=5)
                    break
                except subprocess.TimeoutExpired:
                    given = None
                    if time.monotonic() > until:
                        raise Unusable("the designer took too long") from None
        finally:
            self.interrupt()
        try:
            data = json.loads(said)
            result = data[-1] if isinstance(data, list) else data
            answer, is_error = str(result.get("result") or result.get("subtype")), bool(result.get("is_error"))
            denied = result.get("permission_denials")
        except ValueError:
            answer, is_error, denied = (said + trouble).decode("utf-8", "replace")[-300:], True, None
        if denied:
            raise Away(f"the designer cannot see its pictures: {json.dumps(denied)[:250]}")
        if is_error:
            raise (Away if AWAY.search(answer) else Unusable)(f"the designer stopped: {answer[:250]}")
        return answer

    def design(self, order: dict) -> dict:
        book = json.dumps(order, ensure_ascii=False)
        folder = Path(tempfile.mkdtemp(prefix="jacket-"))

        def drawn(text: str) -> list[str]:
            made, trouble = [], "no drawing"
            for one in DRAWN.findall(text):
                try:
                    made.append(cleaned(one, order["title"], order.get("authors", [])))
                except Unusable as problem:
                    trouble = str(problem)
            if not made:
                raise Unusable(trouble)
            return made

        def judged(name: str, jackets: list[str]) -> tuple[str, dict]:
            (folder / name).write_bytes(sheet(jackets))
            said = verdict_of(self.ask(folder, JUDGE.format(title=order["title"], authors=", ".join(order.get("authors", [])), picture=name, count=len(jackets)), JURY), len(jackets))
            return jackets[said["pick"] - 1], {**said, "picture": name}

        def better(jacket: str, said: dict, request: str) -> list[str]:
            try:
                return drawn(self.ask(folder, request.format(book=book, jacket=jacket, ink=ink_of(jacket), **{name: said[name] for name in ("picture", "pick", "sees", "fix")})))
            except Unusable as problem:
                print(f"jacket: a correction is left out: {problem}", flush=True)
                return []

        try:
            jacket, said = judged("drafts.png", drawn(self.ask(folder, DRAFT.format(book=book)))[:MOST_DRAFTS])
            for name, request in (("second.png", REDRAW), ("last.png", FINISH)):
                if made := better(jacket, said, request)[:2]:
                    jacket, said = judged(name, [jacket, *made])
            return {**finished(jacket), "drawing": jacket}
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def interrupt(self) -> None:
        child, self.child = self.child, None
        if child and child.poll() is None:
            child.kill()
