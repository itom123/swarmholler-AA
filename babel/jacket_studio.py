from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable

from lxml import etree

import closed_browser
import cover_make
from closed_browser import Answer, Browser
from ocr_engine import hidden

BRIEF, JURY, READER, COLOURS = (Path(__file__).resolve().parent / name for name in ("jacket-brief.md", "jacket-jury.md", "jacket-reader.md", "jacket-colour.md"))
MEASURE = Path(__file__).resolve().parent / "press/ink.js"
DESK = "https://jacket.invalid/"
RULES = "default-src 'none'; style-src 'unsafe-inline'; img-src blob:"
SVG = "http://www.w3.org/2000/svg"
WIDE, HIGH = 1000, 1500
SCALE = 2
DRAFTS_EACH = 2
FINALISTS = 2
CYCLES = 2
IN_A_ROW = 3
LIKE = 0.8
LEAD = 1.15
MOST_WAYS = 6
COLOUR_TURNS = 2
SEEN = 2.5
HEX = re.compile(r"#[0-9a-f]{6}")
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
STARTS = (
    "Start from the argument. What does this book claim, and what does it change in its reader? Let the whole title act out that claim, so that a stranger feels it without knowing the field.",
    "Start from the words of the title as a picture. Say them aloud, look at their lengths, their rhythm and the mass that they make together. Find the one arrangement in which these words become an unforgettable image of the subject.",
    "Start from beauty. No trick and no wordplay at all. Choose the one typeface, the one colour pair, the one size and the one place on the jacket that make this title feel inevitable. Let proportion and space do everything.",
)
DRAFT = (
    "The book:\n{book}\n\n{start}\n\nWork in this order. 1: What is this book, and what do its readers keep of it? 2: Find eight ideas, one line each. "
    "3: Strike out each idea that fails one of the tests. 4: Draw the two strongest as complete SVG jackets, really different from each other.{notes}"
)
NOTES = "\n\nThe art director sent back all jackets of other designers for this book. Do not repeat them. The reason: {notes}"
REDRAW = (
    "The book:\n{book}\n\nThis is your jacket:\n\n{jacket}\n\nRead the picture {picture} in this folder. Your jacket has the number {number} there. "
    "A stranger who knew nothing says: {stranger}\nThe art director sees: {sees}\nThe art director asks: {fix}\n\n"
    "The true edges of the ink, in units of the viewBox (0 to 1000 across, 0 to 1500 down):\n{ink}\n\n"
    "Answer with two complete SVG jackets. The first keeps the idea and makes it perfect: spacing, alignment, edges, colour, legibility at the small size. "
    "The second is as brave as the idea allows: simpler, with less on the jacket. Never add an effect. Use the measured edges to calculate the exact coordinates."
)
READ = "Read the picture {picture} in this folder. It shows {count} jackets, numbered row by row from the top left. The small ones at the bottom are the same jackets as they stand on a shelf."
COLOUR = (
    "The book:\n{book}\n\nThe approved drawing:\n\n{jacket}\n\nRead the picture {picture} in this folder. It shows the drawing as number 1. The colours in it now are only a working state.\n"
    "The colours of the drawing: {colours}. The first one is the cloth.\nThe cloths that stand near this book on the shelf: {nearby}.{notes}"
)
MORE = (
    "\n\nThis is the second turn. The best colouring until now is {best}, in the same order. The art director sees: {sees} The art director asks: {fix} What is still missing: {missing}\n"
    "Make six new ones that answer this. Two can be finer versions of the best one."
)
CHOOSE = (
    "The book:\n{book}\n\nThe form of this jacket is approved. Judge only the colour now. Read the picture {picture} in this folder. It shows {count} colourings of the same jacket, numbered row by row from the top left. "
    "The small ones at the bottom are the same jackets as they stand on a shelf.\nThe cloths that stand near this book on the shelf: {nearby}.\n"
    "Which colouring makes the idea clearest, belongs most to this book, and has the most beautiful interval between its colours? \"print\" is for a colouring that could not be better chosen."
)
JUDGE = "The book:\n{book}\n\n" + READ + "\n\nThe stranger, who did not know the title, says:\n{strangers}"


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
    rows = [list(enumerate(drawings, 1))[at:at + IN_A_ROW] for at in range(0, len(drawings), IN_A_ROW)]
    shown = [(row, 420) for row in rows] + [(list(enumerate(drawings, 1)), 150)]
    page = "".join(f'<div class=row>{"".join(f"<div>{number}<div class=jacket style=width:{width}px>{one}</div></div>" for number, one in row)}</div>' for row, width in shown)
    return _pictured(_page(page), 24 + 444 * IN_A_ROW, 680 * len(rows) + 300, 1.4)


def measured(drawing: str) -> list[dict]:
    def answer(address: str) -> Answer | None:
        return Answer("text/html", _page(drawing).encode("utf-8"), RULES) if address == DESK else None

    with Browser(closed_browser.program() or "") as browser:
        tab = browser.tab(answer, scripts=True)
        if not tab.visit(DESK, LOAD_SECONDS):
            raise closed_browser.Trouble("the jacket did not open")
        return tab.run(MEASURE.read_text(encoding="utf-8"), WIDE, HIGH)


def ink_of(drawing: str) -> str:
    return "\n".join(f"{one['text']!r}: left {one['left']}, right {one['right']}, top {one['top']}, bottom {one['bottom']}" + (", RUNS OFF THE JACKET" if one["isCut"] else "") for one in measured(drawing))


def title_leads(drawing: str, title: str) -> bool:
    largest = {True: 0.0, False: 0.0}
    for one in measured(drawing):
        own = letters(one["text"])
        if own:
            is_title = own <= letters(title)
            largest[is_title] = max(largest[is_title], one["ink"] / one["letters"])
    return largest[False] <= largest[True] * LEAD


def _entries(answer: str, count: int, who: str) -> tuple[dict, dict[int, dict]]:
    try:
        said = json.loads(answer[answer.index("{"):answer.rindex("}") + 1])
        entries = {one["number"]: one for one in said["jackets"]}
    except (ValueError, KeyError, TypeError):
        raise Unusable(f"{who} gave no answer: {answer[:200]}") from None
    if set(entries) != set(range(1, count + 1)):
        raise Unusable(f"{who} did not see each jacket: {answer[:200]}")
    return said, entries


def verdict_of(answer: str, count: int) -> dict:
    said, entries = _entries(answer, count, "the art director")
    if any(one.get("verdict") not in ("print", "develop", "reject") for one in entries.values()):
        raise Unusable(f"the art director gave no verdict: {answer[:200]}")
    order = [number for number in said.get("order") or [] if type(number) is int and number in entries]
    ranked = list(dict.fromkeys([*order, *entries]))
    ranked.sort(key=lambda number: ("print", "develop", "reject").index(entries[number]["verdict"]))
    return {"ranked": ranked, "jackets": entries, "missing": str(said.get("missing") or "")[:1000]}


def colours_of(drawing: str) -> list[str]:
    root = etree.fromstring(drawing.encode("utf-8"))
    found = [part.get(way) for part in root.iter() for way in ("fill", "stroke") if part.get(way)]
    return list(dict.fromkeys(colour.lower() for colour in found if HEX.fullmatch(colour.lower())))


def contrast(one: str, other: str) -> float:
    def light(colour: str) -> float:
        parts = [int(colour[at:at + 2], 16) / 255 for at in (1, 3, 5)]
        red, green, blue = (part / 12.92 if part < 0.04045 else ((part + 0.055) / 1.055) ** 2.4 for part in parts)
        return 0.2126 * red + 0.7152 * green + 0.0722 * blue

    dark, bright = sorted((light(one), light(other)))
    return (bright + 0.05) / (dark + 0.05)


def coloured(drawing: str, way: dict) -> str | None:
    old = colours_of(drawing)
    try:
        new = {str(key).lower(): str(value).lower() for key, value in way["colours"].items()}
    except (KeyError, TypeError, AttributeError):
        return None
    if not old or not set(old) <= set(new) or not all(HEX.fullmatch(new[colour]) for colour in old) or len({new[colour] for colour in old}) != len(old):
        return None
    if any(contrast(new[old[0]], new[colour]) < min(SEEN, contrast(old[0], colour)) for colour in old[1:]):
        return None
    return re.sub(r"#[0-9a-fA-F]{6}", lambda found: new.get(found[0].lower(), found[0]), drawing)


def ways_of(answer: str, drawing: str) -> list[str]:
    try:
        ways = json.loads(answer[answer.index("{"):answer.rindex("}") + 1])["ways"]
    except (ValueError, KeyError, TypeError):
        raise Unusable(f"the colourist gave no colours: {answer[:200]}") from None
    made = [one for way in ways if (one := coloured(drawing, way))]
    if not made:
        raise Unusable(f"no colouring can be used: {answer[:200]}")
    return list(dict.fromkeys(made))[:MOST_WAYS]


def is_read(seen: dict, title: str, authors: list[str]) -> bool:
    def plain(text: str) -> str:
        return "".join(letter for letter in unicodedata.normalize("NFKD", text).casefold() if letter.isalnum())

    def alike(told, wanted: str) -> bool:
        read, right = plain(str(told or "")), plain(wanted)
        return right in read or SequenceMatcher(None, read, right, autojunk=False).ratio() >= LIKE

    without_years = re.sub(r"\b\d{4}\b", "", title)
    enough = [title, *(part for part in (re.split(r"[:：]", title)[0], without_years) if plain(part))]
    is_title = any(alike(seen.get("title"), part) for part in enough)
    return is_title and all(alike(part, author) for part, author in [(seen.get("author"), " ".join(authors))] if len(authors) == 1)


def finished(drawing: str) -> dict:
    return cover_make.as_pictures(_pictured(_page(f"<div class=jacket>{drawing}</div>"), WIDE, HIGH, SCALE))


class Studio:
    def __init__(self, model: str, beat: Callable[[], None] = lambda: None):
        self.model = model
        self.beat = beat
        self.children: set[subprocess.Popen] = set()
        self.guard = threading.Lock()

    def ask(self, folder: Path, text: str, brief: Path = BRIEF) -> str:
        environment = {name: os.environ[name] for name in KNOWN if name in os.environ}
        command = [
            program() or "claude", "-p", "--model", self.model, "--output-format", "json", "--max-budget-usd", BUDGET_USD, "--setting-sources", "project", "--permission-mode", "default",
            "--strict-mcp-config", "--tools", "Read", "--no-session-persistence", "--system-prompt-file", str(brief), "--effort", "high",
        ]
        until = time.monotonic() + ASK_SECONDS
        child = subprocess.Popen(command, cwd=folder, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=hidden())
        with self.guard:
            self.children.add(child)
        try:
            given = text.encode("utf-8")
            while True:
                self.beat()
                try:
                    said, trouble = child.communicate(given, timeout=5)
                    break
                except subprocess.TimeoutExpired:
                    given = None
                    if time.monotonic() > until:
                        raise Unusable("the designer took too long") from None
        finally:
            self.stop(child)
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

    def design(self, order: dict, nearby: list[str] | None = None) -> dict:
        book = json.dumps(order, ensure_ascii=False)
        neighbours = ", ".join(nearby or []) or "not known"
        title, authors = order["title"], order.get("authors", [])
        folder = Path(tempfile.mkdtemp(prefix="jacket-"))
        shown = 0

        def drawn(text: str) -> list[str]:
            made, trouble = [], "no drawing"
            for one in DRAWN.findall(text):
                try:
                    clean = cleaned(one, title, authors)
                    if title_leads(clean, title):
                        made.append(clean)
                    else:
                        trouble = "the author is larger than the title"
                except Unusable as problem:
                    trouble = str(problem)
            if not made:
                raise Unusable(trouble)
            return made[-DRAFTS_EACH:]

        def together(requests: list[str]) -> list[list[str]]:
            def one(text: str) -> list[str] | Unusable:
                try:
                    return drawn(self.ask(folder, text))
                except Unusable as problem:
                    return problem

            with ThreadPoolExecutor(len(requests)) as pool:
                answers = list(pool.map(one, requests))
            for problem in answers:
                if isinstance(problem, Unusable):
                    print(f"jacket: a designer is left out: {problem}", flush=True)
            if all(isinstance(answer, Unusable) for answer in answers):
                raise answers[0]
            return [answer for answer in answers if not isinstance(answer, Unusable)]

        def judged(jackets: list[str]) -> list[dict]:
            nonlocal shown
            shown += 1
            picture, count = f"jackets-{shown}.png", len(jackets)
            (folder / picture).write_bytes(sheet(jackets))
            _, seen = _entries(self.ask(folder, READ.format(picture=picture, count=count), READER), count, "the stranger")
            strangers = json.dumps([{**seen[number], "read_it_right": is_read(seen[number], title, authors)} for number in range(1, count + 1)], ensure_ascii=False)
            said = verdict_of(self.ask(folder, JUDGE.format(book=book, picture=picture, count=count, strangers=strangers), JURY), count)
            ranked = []
            for number in said["ranked"]:
                one, stranger = said["jackets"][number], seen[number]
                verdict = one["verdict"] if one["verdict"] != "print" or is_read(stranger, title, authors) else "develop"
                ranked.append({
                    "jacket": jackets[number - 1], "number": number, "picture": picture, "verdict": verdict, "missing": said["missing"], "stranger": json.dumps(stranger, ensure_ascii=False)[:1200],
                    **{name: str(one.get(name) or "nothing")[:1500] for name in ("sees", "fix")},
                })
            print(f"jacket: round {shown}: {' '.join(one['verdict'] for one in ranked)}", flush=True)
            return sorted(ranked, key=lambda one: ("print", "develop", "reject").index(one["verdict"]))

        def improved(finalists: list[dict]) -> list[dict]:
            names = ("jacket", "picture", "number", "stranger", "sees", "fix")
            made = together([REDRAW.format(book=book, ink=ink_of(one["jacket"]), **{name: one[name] for name in names}) for one in finalists])
            return judged([*(one["jacket"] for one in finalists), *(jacket for some in made for jacket in some)])

        def in_colour(jacket: str) -> str:
            notes, best, form = "", [], f"form-{shown}.png"
            (folder / form).write_bytes(sheet([jacket]))
            for turn in range(1, COLOUR_TURNS + 1):
                try:
                    made = ways_of(self.ask(folder, COLOUR.format(book=book, jacket=jacket, picture=form, colours=", ".join(colours_of(jacket)), nearby=neighbours, notes=notes), COLOURS), jacket)
                except Unusable as problem:
                    if not best:
                        raise
                    print(f"jacket: a colourist is left out: {problem}", flush=True)
                    break
                ways, picture = list(dict.fromkeys([*best, *made])), f"colours-{turn}.png"
                (folder / picture).write_bytes(sheet(ways))
                said = verdict_of(self.ask(folder, CHOOSE.format(book=book, picture=picture, count=len(ways), nearby=neighbours), JURY), len(ways))
                first = said["jackets"][said["ranked"][0]]
                best = [ways[said["ranked"][0] - 1]]
                print(f"jacket: colour {turn}: {' '.join(said['jackets'][number]['verdict'] for number in said['ranked'])}", flush=True)
                notes = MORE.format(best=", ".join(colours_of(best[0])), sees=first.get("sees"), fix=first.get("fix"), missing=said["missing"])
            if first["verdict"] == "reject":
                raise Unusable(f"the art director sent back all colours: {said['missing']}")
            return best[0]

        try:
            notes, approved = "", None
            for _ in range(CYCLES):
                ranked = judged([jacket for some in together([DRAFT.format(book=book, start=start, notes=notes) for start in STARTS]) for jacket in some])
                for finalists in (FINALISTS, 1):
                    approved = next((one for one in ranked if one["verdict"] == "print"), approved)
                    chosen = [one for one in ranked if one["verdict"] != "reject"][:finalists]
                    if not chosen or finalists == 1 and chosen[0]["verdict"] == "print":
                        break
                    ranked = improved(chosen)
                approved = next((one for one in ranked if one["verdict"] == "print"), approved)
                if approved:
                    jacket = in_colour(approved["jacket"])
                    return {**finished(jacket), "drawing": jacket}
                notes = NOTES.format(notes=f"{ranked[0]['missing']} The best one was this: {ranked[0]['sees']} It failed because of this: {ranked[0]['fix']}")
            raise Unusable(f"the art director sent back all jackets: {ranked[0]['missing']}")
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def stop(self, child: subprocess.Popen) -> None:
        with self.guard:
            self.children.discard(child)
        if child.poll() is None:
            child.kill()

    def interrupt(self) -> None:
        for child in list(self.children):
            self.stop(child)
