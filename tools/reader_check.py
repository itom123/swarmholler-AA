#!/usr/bin/env python3
from __future__ import annotations

import argparse
import contextlib
import hashlib
import html
import importlib
import io
import json
import os
import random
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zipfile
import zlib
from pathlib import Path
from typing import NamedTuple, Sequence

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import made_up_books
import pypdf
import reader_upstream as upstream

CHROMES = (
    "google-chrome-stable", "google-chrome", "chromium", "chrome",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
)
WORDS = "harbour lantern orchard quarry meridian tide granite almanac causeway thicket ember belfry compass window letter winter paper garden river stone".split()
FORMULA = '<math xmlns="http://www.w3.org/1998/Math/MathML"><mfrac><mi>a</mi><mi>b</mi></mfrac></math>'
CHAPTERS = 5
PARTS = ("desktop", "covers", "printedPages", "links", "samePage", "twoForms", "phone", "shelfLights", "lights", "tablet", "notebook", "translation", "xray", "beyond", "own", "pieces")
GARDEN_SMALL = [[17, "#000000", 6, [-500, 400, 1000, 0]], [18, "#fbf719", 60, [-500, 700, 1000, 0]]]
GARDEN_WHOLE = [[17, "#000000", [-4000, 3200, 48, 8000, 0, 48]], [18, "#fbf719", [-4000, 5600, 480, 8000, 0, 480]]]
GARDEN_PICTURE = "0a1b2c3d-0000-4000-8000-00000000000a.png"
DESIGN = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1500"><rect width="1000" height="1500" fill="{ground}"/><text x="80" y="700" font-size="150" font-family="serif" fill="#1f1d1a">{title}</text></svg>'
GROUNDS = ("#d9772e", "#4c9a6b")
NAMES = (("lantern", "term", "The light of the watch.", "Orchard"), ("Orchard", "work", "The trees behind the wall.", "lantern"))
DOWNLOADS = 3
PORTS = range(20000, 32000)


class Book(NamedTuple):
    title: str
    author: str
    ext: str


BOOKS = {
    "pdf": Book("Notes on the Harbour", "Ines Varga", "pdf"),
    "epub": Book("Reading the Orchard", "Priya Raman", "epub"),
    "txt": Book("The Quiet Quarry", "Tobias Achterberg", "txt"),
    "designed": Book("The Measure of the Tide", "Nadia Okafor", "epub"),
    "printed": Book("A Ledger of Rain", "Lucia Ferrand", "epub"),
    "linked": Book("The Way to the Lantern", "Omar Lindqvist", "epub"),
    "linkedPdf": Book("Signs on the Causeway", "Greta Mbeki", "pdf"),
    "scan": Book("Plates of the Quarry", "Yusuf Lindahl", "pdf"),
}
ONLY_FOR = {"scan": "pieces"}
SCAN_PAGES, SCAN_WIDTH, SCAN_HEIGHT = 120, 400, 600
OUTSIDE = "https://example.org/tide?day=1"
LINKED_PAGES = (3, 20)
CAPPED_PAGE, CAP_SIZE = 5, 59
CAPITALS = {"I": 0.33, "J": 0.39, "F": 0.56, "P": 0.56, "S": 0.56, "E": 0.61, "L": 0.61, "T": 0.61, "Z": 0.61, "M": 0.89, "W": 0.94}


def paragraphs(chance: random.Random, count: int) -> list[str]:
    return [" ".join(" ".join(chance.choices(WORDS, k=11)).capitalize() + "." for _ in range(5)) for _ in range(count)]


def bound(parts: list[bytes], info: int) -> bytes:
    out, places = io.BytesIO(), []
    out.write(b"%PDF-1.5\n")
    for n, part in enumerate(parts, 1):
        places.append(out.tell())
        out.write(b"%d 0 obj\n%s\nendobj\n" % (n, part))
    start = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(parts) + 1) + b"".join(b"%010d 00000 n \n" % place for place in places))
    out.write(b"trailer\n<< /Size %d /Root 1 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(parts) + 1, info, start))
    return out.getvalue()


def capped(rows: list[str]) -> list[str]:
    rows = [rows[0], *(row.lower() for row in rows[1:])]
    left = 62 + round(CAPITALS.get(rows[0][0], 0.72) * CAP_SIZE)
    beside = [f"BT /F1 11 Tf {left} {530 - 16 * n} Td ({(row[1:] if n == 0 else row)[:46]}) Tj ET" for n, row in enumerate(rows[:3])]
    beside.insert(1, f"BT /F1 {CAP_SIZE} Tf 60 498 Td ({rows[0][0]}) Tj ET")
    return beside + [f"BT /F1 11 Tf 60 {530 - 16 * n} Td ({row[:62]}) Tj ET" for n, row in enumerate(rows) if n > 2]


def made_up_pdf(title: str, author: str, chance: random.Random, links: bool = False) -> bytes:
    pages = CHAPTERS * 8
    first = 5
    contents, chapters = [], range(CHAPTERS)
    for page in range(pages):
        lines = [f"BT /F1 20 Tf 60 570 Td ({title if page == 0 else f'Chapter {page // 8 + 1}'}) Tj ET"] if page % 8 == 0 else []
        rows = paragraphs(chance, 28)
        lines += capped(rows) if page + 1 == CAPPED_PAGE else [f"BT /F1 11 Tf 60 {530 - 16 * n} Td ({line[:62]}) Tj ET" for n, line in enumerate(rows)]
        contents.append(zlib.compress("\n".join(lines).encode()))
    marks = first + 2 * pages
    parts = [
        b"<< /Type /Catalog /Pages 2 0 R /Outlines 4 0 R >>",
        f"<< /Type /Pages /Count {pages} /Kids [{' '.join(f'{first + 2 * n} 0 R' for n in range(pages))}] >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Times-Roman >>",
        f"<< /Type /Outlines /First {marks} 0 R /Last {marks + CHAPTERS - 1} 0 R /Count {CHAPTERS} >>".encode(),
    ]
    linked, target = LINKED_PAGES
    signs = "".join(f" << /Type /Annot /Subtype /Link /Rect [{left} 340 {left + 100} 380] {leads} >>" for left, leads in (
        (60, f"/Dest [{first + 2 * (target - 1)} 0 R /Fit]"), (180, f"/A << /S /URI /URI ({OUTSIDE}) >>"), (300, "/A << /S /URI /URI (file:///C:/gone.htm) >>")))
    for n, data in enumerate(contents):
        notes = f" /Annots [{signs} ]" if links and n + 1 == linked else ""
        parts.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 432 648] /Resources << /Font << /F1 3 0 R >> >> /Contents {first + 2 * n + 1} 0 R{notes} >>".encode())
        parts.append(f"<< /Filter /FlateDecode /Length {len(data)} >>\nstream\n".encode() + data + b"\nendstream")
    for n in chapters:
        beside = (f" /Prev {marks + n - 1} 0 R" if n else "") + (f" /Next {marks + n + 1} 0 R" if n + 1 < CHAPTERS else "")
        parts.append(f"<< /Title (Chapter {n + 1}) /Parent 4 0 R /Dest [{first + 16 * n} 0 R /Fit]{beside} >>".encode())
    parts.append(f"<< /Title ({title} by hand) /Author ({author}) >>".encode())
    return bound(parts, info=len(parts))


def made_up_scan(title: str, author: str, chance: random.Random) -> bytes:
    pages = range(SCAN_PAGES)
    pictures = 4 + 2 * SCAN_PAGES
    kids = " ".join(f"{4 + 2 * n} 0 R" for n in pages)
    parts = [b"<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Count {SCAN_PAGES} /Kids [{kids}] >>".encode(), f"<< /Title ({title}) /Author ({author}) >>".encode()]
    for n in pages:
        colour = " ".join("0.8" if n % 3 == k else "0.2" for k in range(3))
        drawn = f"q 432 0 0 648 0 0 cm /I Do Q {colour} rg 60 100 312 448 re f".encode()
        parts.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 432 648] /Resources << /XObject << /I {pictures + n} 0 R >> >> /Contents {5 + 2 * n} 0 R >>".encode())
        parts.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(drawn), drawn))
    about = f"<< /Type /XObject /Subtype /Image /Width {SCAN_WIDTH} /Height {SCAN_HEIGHT} /ColorSpace /DeviceGray /BitsPerComponent 8 /Length {SCAN_WIDTH * SCAN_HEIGHT} >>\nstream\n".encode()
    parts += [about + chance.randbytes(SCAN_WIDTH * SCAN_HEIGHT) + b"\nendstream" for _ in pages]
    return bound(parts, info=3)


def made_up_epub(title: str, author: str, chance: random.Random, formulas: bool = False) -> bytes:
    files: dict[str, str | bytes] = {}
    for n in range(1, CHAPTERS + 1):
        parts = paragraphs(chance, 24)
        if formulas:
            parts[3] = parts[3].replace(" ", f" {FORMULA} ", 1)
        files[f"c{n}.xhtml"] = made_up_books.page(f"<h1>Chapter {n}</h1>" + "".join(f"<p>{part}</p>" for part in parts), f"Chapter {n}")
    return made_up_books.epub(files, title=title, author=author)


def made_up_formulas(title: str, author: str, chance: random.Random) -> bytes:
    return made_up_epub(title, author, chance, formulas=True)


def made_up_printed(title: str, author: str, chance: random.Random) -> bytes:
    files, number = {}, 0
    for n in range(1, CHAPTERS + 1):
        parts = []
        for k, part in enumerate(paragraphs(chance, 24)):
            number += k % 2 == 0
            mark = f'<span epub:type="pagebreak" role="doc-pagebreak" id="page{number}" aria-labelledby="pg{number}"></span><span id="pg{number}" hidden="hidden">{number}</span>'
            words = part.split(" ")
            middle = 0 if k == 0 else len(words) // 2
            parts.append(" ".join(words[:middle]) + (" " if middle else "") + (mark if k % 2 == 0 else "") + " ".join(words[middle:]))
        files[f"c{n}.xhtml"] = made_up_books.page(f"<h1>Chapter {n}</h1>" + "".join(f"<p>{part}</p>" for part in parts), f"Chapter {n}")
    return made_up_books.epub(files, title=title, author=author)


def made_up_linked(title: str, author: str, chance: random.Random) -> bytes:
    files = {}
    for n in range(1, CHAPTERS + 1):
        parts = [f"<p>{part}</p>" for part in paragraphs(chance, 24)]
        if n == 1:
            parts[0] = f'<p>Go to <a href="c4.xhtml#far">the far lantern</a> or look at <a href="{OUTSIDE}">the tide of today</a>.</p>'
        if n == 4:
            parts[12] = f'<p id="far">Here stands it. {parts[12][3:]}'
        files[f"c{n}.xhtml"] = made_up_books.page(f"<h1>Chapter {n}</h1>" + "".join(parts), f"Chapter {n}")
    return made_up_books.epub(files, title=title, author=author)


def made_up_linked_pdf(title: str, author: str, chance: random.Random) -> bytes:
    return made_up_pdf(title, author, chance, links=True)


def made_up_text(title: str, author: str, chance: random.Random) -> bytes:
    chapters = [f"CHAPTER {n + 1}\n\n" + "\n\n".join(paragraphs(chance, 16)) for n in range(CHAPTERS)]
    return "\n\n".join([title, f"by {author}", *chapters]).encode()


def open_library(home: Path, page: Path, chrome: str):
    os.environ.update(
        BABEL_DATA_DIR=str(home / "data"), BABEL_READING_ROOM_ROOT=str(home / "room"), BABEL_PAGE=str(page.resolve()), BABEL_MAIL_TRANSPORT="console",
        BABEL_LEGACY_ORIGIN="http://127.0.0.1:9", BABEL_PUBLIC_ORIGIN="http://127.0.0.1", BABEL_CHROME=chrome)
    for folder in ("data", "room"):
        (home / folder).mkdir()
    server = importlib.import_module("server")
    server.init_db()
    return server


def backwards(text: str) -> str:
    return re.sub(r"[^\W\d_]+", lambda word: word[0][::-1], text)


def read_names(user: dict) -> dict:
    words = lambda name: re.search(rf"\b{name}(?: \w+){{4}}", user["text"])
    return {"gist": "A light stands by the trees.", "items": [
        {"name": name, "kind": kind, "is": said, "facts": [[found[0], f"{said[:-1]} here."]] if (found := words(name)) else [], "with": [[other, "beside it"]]}
        for name, kind, said, other in NAMES]}


def carry_names(user: dict) -> dict:
    rows = user["rows: id, name, also, kind, gender, is"]
    return {"manner": "Plain.", "items": [[row[0], backwards(row[1]), [[form, backwards(form)] for form in row[2]], backwards(row[5])] for row in rows]}


def settle_names(user: dict) -> dict:
    rows = user["rows: id, name, also, kind, gender, mentions, is"]
    return {"about": "A made-up book.", "items": [{"ids": [row[0]], "name": row[1], "also": row[2], "kind": row[3], "is": row[6]} for row in rows]}


def translate_text(user: dict) -> dict:
    return {"paragraphs": [{"id": row["id"], "sentences": [[" ".join(text.split()[:3]), backwards(text)] for text in row["sentences"]]} for row in user["paragraphs"]], "terms": []}


def hear_echoes(user: dict[str, object]) -> dict[str, object]:
    if rows := user.get("rows: id, times, words, some places"):
        return {"echoes": [[number, words, "refrain", 3] for number, _, words, _ in rows[:1]]}
    return {"echoes": [[number, backwards(words)] for number, words, _ in user["rows: id, words, some places"]]}


def know_the_titles(user: dict[str, object]) -> dict[str, object]:
    return {"titles": [backwards(user["book"]["title"])], "author": backwards(user["book"]["author"])}


def printed(name: str) -> str:
    return f"{backwards(name)[:-1]}y"


def know_the_forms(user: dict[str, object]) -> dict[str, object]:
    return {"forms": [[number, [printed(name), *(f"{backwards(name)} {extra}" for extra in "abcd")]] for number, name, *_ in user["rows: id, name, kind, what it is, form"]]}


def answer_backwards(said: list[dict[str, str]], _warmth: float) -> str:
    system, user = said[0]["content"], json.loads(said[1]["content"])
    if '"titles"' in system and "German" not in system:
        return json.dumps({"titles": []})
    tasks = (('"titles"', know_the_titles), ('"forms"', know_the_forms), ('"keep"', lambda user: {"keep": [row[0] for row in user["rows: id, term, mentions, is"]]}), ('"echoes"', hear_echoes), ('"manner"', carry_names), ('"ids"', settle_names), ('"notes"', lambda user: {"notes": [[number, backwards(text)] for number, text in user["notes"]]}), ('"gist"', read_names))
    return json.dumps(next((task for sign, task in tasks if sign in system), translate_text)(user))


def pages_in_pdf(path: Path) -> list[str]:
    with path.open("rb") as file:
        return [page.extract_text() for page in pypdf.PdfReader(file).pages]


def translate_for(server) -> None:
    translator, xray = (importlib.import_module(name) for name in ("translator", "xray"))
    translator.is_on = lambda: True
    server.TRANSLATOR = translator.Translator(answer_backwards)
    server.TRANSLATOR.start(server.DATA_DIR / "translations")
    server.XRAYS = xray.Xrays(server.TRANSLATOR, read=lambda stored, data: pages_in_pdf(stored.path) if stored.extension == "pdf" else xray.pages_of(stored, data))
    server.XRAYS.start(server.DATA_DIR)


def fill(server, parts: Sequence[str] = PARTS) -> tuple[str, dict[str, dict[str, str]]]:
    chance, items = random.Random(7), {}
    make = {"pdf": made_up_pdf, "epub": made_up_epub, "txt": made_up_text, "designed": made_up_formulas, "printed": made_up_printed, "linked": made_up_linked, "linkedPdf": made_up_linked_pdf, "scan": made_up_scan}
    with server.db() as conn:
        conn.execute("INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(1,'reader','reader@example.invalid','Mira Solberg','-','member','active')")
        for kind, (title, author, ext) in BOOKS.items():
            if kind in ONLY_FOR and ONLY_FOR[kind] not in parts:
                continue
            item, data = str(uuid.UUID(int=chance.getrandbits(128), version=4)), make[kind](title, author, chance)
            key = f"uploads/{item}/original.{ext}"
            (server.VAULT / key).parent.mkdir(parents=True)
            (server.VAULT / key).write_bytes(data)
            conn.execute("INSERT INTO items(id,owner_id,kind,title,authors,visibility,metadata_state) VALUES(?,1,'book',?,?,'public','ready')", (item, title, json.dumps([author])))
            conn.execute(
                "INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256) VALUES(?,?,?,?,?,?,?,?)",
                (str(uuid.uuid4()), item, key, f"made-up.{ext}", ext, server.MIME_BY_EXT.get(ext, "text/plain"), len(data), hashlib.sha256(data).hexdigest()))
            items[kind] = {"id": item, "title": title, "author": author, "size": len(data)}
        session = server.make_session(conn, 1)
        conn.commit()
    return session, items


def open_doors(server, items: dict[str, dict[str, str]]) -> None:
    edition = {"title": "Orchard (Harbour Classics)", "author": "Leila Haddad", "year": "1987", "lang": "en", "format": "epub", "content_type": "book", "md5": "c" * 32, "name": "c.epub", "btih": "c" * 40, "source_id": 7, "download_id": 7}

    def found(names: list[dict], _carried, _own, _to, _shelf, _known, book, *_rest) -> dict[str, dict]:
        door = {"items": [items["epub"]["id"]]} if book.item == items["pdf"]["id"] else {"rows": [edition]}
        return {one["id"]: door for one in names if one["kind"] == "work"}

    server.doors.doors = found


def find_a_translation(server) -> None:
    beyond, budget = (importlib.import_module(name) for name in ("beyond", "deep_index"))
    before = beyond.ask_index

    def answer(context, user, part: str, asked: dict) -> tuple[int, list[dict], str]:
        if part != "precedent":
            return before(context, user, part, asked)
        counts = [9 if form.endswith("y") else 1 if form[-2:-1] == " " else 0 for form in asked["forms"]]
        return 200, [{"title": asked["titles"][0], "author": asked["authors"][0], "year": "1991", "lang": "de", "format": "epub", "content_type": "book", "md5": "d" * 32, "name": "d.epub", "btih": "d" * 40, "source_id": "md5:d", "download_id": "md5:d", "parts": 90, "counts": counts}], "3000000"

    beyond.ask_index = answer
    with server.db() as conn:
        conn.execute("UPDATE deep_rules SET search_enabled=1, daily_nanodollars=? WHERE id=1", (budget.NANO,))
        conn.commit()


def find_works(server) -> None:
    def work(title: str, author: str, state: str, name: str) -> dict:
        edition = {"title": title, "year": 1991, "format": "epub", "size": 900_000, "language": "en", "md5": name * 32, "state": state, "reason": "", "way": {"mode": "file", "md5": name * 32, "id": f"md5:{name}", "name": "made-up.epub"}, "place": name * 40, "seeds": 9}
        return {"name": title.lower(), "title": title, "author": author, "year": 1991, "language": "en", "kind": "book", "found_by": [], "points": 2.0, "copies": 1, "state": state, "reason": "", "at_source_z": False, "editions": [edition]}

    works = [work("Night Ferries and Other Short Crossings of the Inner Sea", "Leila Haddad", "ready", "e"), work("Harbour Lights", "Tobias Achterberg", "uncertain", "f")]
    importlib.import_module("beyond").ask_service = lambda *_: (200, {"works": works, "count": 2, "asked": ["local index"], "silent": [], "seconds": 0.1}, None)
    importlib.import_module("orders").has_room = lambda *_: True


def find_lines(server, known: dict[str, str]) -> str:
    beyond = importlib.import_module("beyond")
    line = " ".join(said_in(server, known)[2][1].split()[:9])
    with server.db() as conn:
        conn.execute("UPDATE items SET year=1984 WHERE id=?", (known["id"],))
        conn.commit()

    def row(name: str, title: str, author: str, before: str, hit: str, after: str) -> dict:
        return {
            "title": title, "author": author, "year": "1984", "lang": "en", "format": "epub", "content_type": "book", "md5": name * 32, "name": f"{name}.epub", "btih": name * 40,
            "source_id": f"md5:{name}", "download_id": f"md5:{name}", "line": {"before": before, "hit": hit, "after": after, "share": 1.0}}

    def answer(_context, _user, _part: str, asked: dict) -> tuple[int, list[dict], str]:
        return 200, [
            row("a", "Night Ferries and Other Short Crossings of the Inner Sea", "Leila Haddad", "She wrote it over the door: ", asked["text"], ". Nobody answered her, and the door stayed as it was."),
            row("b", known["title"], known["author"], "", line, " and so on.")], "3000000"

    beyond.ask_index, beyond.plan = answer, lambda *_: []
    return line


def read_the_pages(server, pdf: dict[str, str]) -> dict[str, object]:
    lane_of, pages_of = (importlib.import_module(name) for name in ("book_pages_lane", "xray"))
    lane = lane_of.Lane(server.DATA_DIR, lambda stored, data: pages_in_pdf(stored.path) if stored.extension == "pdf" else pages_of.pages_of(stored, data))
    lane_of.book_pages.create(lane.data)
    with contextlib.closing(server.db()) as conn, contextlib.closing(lane_of.book_pages.connect(lane.data)) as index:
        lane.round(conn, index)
        key = conn.execute("SELECT storage_key FROM item_files WHERE item_id=?", (pdf["id"],)).fetchone()[0]
    page = 9
    return {"page": page, "line": " ".join(pages_in_pdf(server.VAULT / key)[page - 1].split()[20:29])}


def said_in(server, book: dict[str, str]) -> list[list[str]]:
    with server.db() as conn:
        key = conn.execute("SELECT storage_key FROM item_files WHERE item_id=?", (book["id"],)).fetchone()[0]
    with zipfile.ZipFile(server.VAULT / key) as held:
        chapters = [held.read(next(name for name in held.namelist() if name.endswith(f"c{n}.xhtml"))).decode() for n in range(1, CHAPTERS + 1)]
    return [[" ".join(html.unescape(re.sub(r"<span[^>]*>[^<]*</span>|<[^>]+>", "", part)).split()) for part in re.findall(r"<p>(.*?)</p>", chapter, re.S)] for chapter in chapters]


def notes_in_an_epub(said: list[list[str]]) -> dict:
    lit, under, beside, barred = said[1][2], said[1][4], said[1][5], said[1][7]
    words = " ".join(under.split()[3:6])
    first = under.index(words)
    wave = [value for k in range(12) for value in ((round(8.5 * len(words)) if k else 0), 3 if k % 2 else -3, 8)]
    scrawl = [[17, "#4e69c9", [value for k in range(40) for value in (60 if k else 8 * row, (240 if k % 2 else -240) if k else 400 * (row + 1), 40)]] for row in range(3)]
    return {"notes": [
        {"k": "lit", "c": "yellow", "t": lit, "b": said[1][1][-80:], "a": said[1][3][:80]},
        {"k": "on", "t": words, "b": under[:first][-80:], "a": under[first + len(words):][:80], "s": [[17, "#b33e39", wave]]},
        {"k": "note", "t": beside[:60], "b": under[-80:], "a": beside[60:140], "w": 300, "h": 190, "s": scrawl},
        {"k": "by", "t": barred, "b": said[1][6][-80:], "a": said[1][8][:80], "e": 0, "s": [[17, "#000000", [-60, 0, 8, 0, 50, 0, 0, 50, 0]]]},
    ]}


def red_and_blue() -> bytes:
    def part(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    rows = (b"\0" + bytes((210, 60, 50)) * 40 + bytes((50, 90, 200)) * 40) * 40
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", 80, 40, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(rows)) + part(b"IEND", b"")


def write_on_the_tablet(server, home: Path, book: dict[str, str], novel: dict[str, str]) -> str:
    sys.path.insert(0, str(ROOT))
    made = importlib.import_module("test_babel_paper")
    place = home / "tablet"
    place.mkdir()
    os.environ["BABEL_PAPER_INDEX"] = str(place / "notes.sqlite3")
    notes = made.Notes(place / "notes.sqlite3")
    document = notes.document("Notes on the Harbour", "pdf")
    drawn = notes.page(document, ("highlight", "marked on the tablet"), source_page=3, ink=True)
    notes.guess(drawn, "lighthouse")
    chapters = said_in(server, novel)
    printed = notes.document("The printed one", "epub")
    tied = notes.page(printed, ("highlight", chapters[1][2]), ink=True)
    garden = notes.document("Garden")
    beds = [notes.page(garden, ("typed", f"harbour {number}"), ink=True) for number in range(3)]
    notes.conn.close()
    with server.db() as conn:
        conn.execute("UPDATE users SET role='admin' WHERE id=1")
        conn.execute("INSERT INTO audit_log(action,target_type,target_id) VALUES('user.bootstrap_admin','user','1')")
        conn.executemany("INSERT INTO remarkable_documents(id,status,available_at,created_at) VALUES(?,'known',?,?)", [(one, made.WHEN, made.WHEN) for one in (document, garden)])
        sums = [conn.execute("SELECT sha256 FROM item_files WHERE item_id=?", (one["id"],)).fetchone()[0] for one in (book, novel)]
        conn.commit()
    ledger = sqlite3.connect(place / "identity.sqlite3")
    ledger.executescript(made.LEDGER)
    for name, kind, sha256 in ((document, "pdf", sums[0]), (printed, "epub", sums[1])):
        ledger.execute("INSERT INTO originals VALUES(?,?,1,1,?,1,?)", (name, kind, sha256, made.WHEN))
        ledger.execute("INSERT INTO latest VALUES(?,?,1,1)", (name, kind))
    ledger.commit()
    ledger.close()
    middle = 324 * 227 / 72
    stroke = [[17, "#b33e39", [-300 * 8, round(middle * 8), 40 * 8, 600 * 8, 0, 40 * 8]]]
    layer = {"old": False, "strokes": stroke, "lit": [["yellow", "marked on the tablet", [[-200, middle / 2 - 30, 400, 60]]]]}
    layers = sqlite3.connect(place / "layers.sqlite3")
    layers.executescript(made.LAYERS)
    small, whole = ({"old": False, "rows": [], "strokes": strokes, "lit": [], "pictures": [[GARDEN_PICTURE, [-400, 1500, 400, 1500, -400, 1900], [0, 0, 1, 1]]]} for strokes in (GARDEN_SMALL, GARDEN_WHOLE))
    for revision, form, data in ((drawn, 1, layer), (tied, 2, notes_in_an_epub(chapters)), *((bed, 4, whole) for bed in beds)):
        layers.execute("INSERT INTO layers VALUES(?,'1',?,?)", (revision, form, zlib.compress(json.dumps(data).encode())))
    for bed in beds:
        layers.execute("INSERT INTO sheets VALUES(?,'1','',-810,0,1620,2160,2160,?)", (bed, zlib.compress(json.dumps(small).encode())))
        layers.execute("INSERT INTO pictures VALUES(?,?,'1',?)", (bed, GARDEN_PICTURE, red_and_blue()))
    layers.commit()
    layers.close()
    importlib.import_module("paper_index").start()
    return garden


def look_at_the_epubs(server, folder: Path):
    pages_lane = importlib.import_module("pages_lane")
    lane = pages_lane.make_lane()
    lane.press.engine = lambda: folder
    with server.db() as conn:
        pages_lane.fill(conn)
        for sha256, key in conn.execute("SELECT sha256, storage_key FROM item_files WHERE extension='epub'").fetchall():
            lane.look(conn, sha256, server.VAULT / key)
    return lane


def print_when(sign: Path, server, lane) -> None:
    while not sign.exists():
        time.sleep(0.2)
    with server.db() as conn:
        lane.serve(conn)


def design_when(sign: Path, server, book: dict[str, str]) -> None:
    jackets, studio = importlib.import_module("jackets"), importlib.import_module("jacket_studio")
    drawings = [DESIGN.format(ground=ground, title=html.escape(book["title"])) for ground in GROUNDS]
    made = [{**studio.finished(drawing), "drawing": drawing} for drawing in drawings]
    for number, design in enumerate(made, 1):
        while not sign.with_name(f"{sign.name}-{number}").exists():
            time.sleep(0.2)
        with server.db() as conn:
            row = conn.execute("SELECT * FROM items WHERE id=?", (book["id"],)).fetchone()
            key = jackets.key_of(server.item_for(conn, {"id": 1}, row))
            jackets.keep(server.DATA_DIR, key, design)
            conn.execute(
                "INSERT INTO jackets(key,width,height,tint,tried_at) VALUES(?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET tint=excluded.tint, tried_at=excluded.tried_at",
                (key, design["width"], design["height"], design["tint"], number))
            conn.commit()


def install(home: Path) -> Path:
    for attempt in range(1, DOWNLOADS + 1):
        try:
            return upstream.engine.install(home)
        except Exception as error:
            print(f"# the engine did not arrive: {type(error).__name__}: {error}", flush=True)
            if attempt == DOWNLOADS:
                raise
            time.sleep(10 * attempt)
    raise AssertionError


def serve(server):
    for port in random.sample(PORTS, 20):
        try:
            site = server.LibraryServer(("127.0.0.1", port), server.Handler)
        except OSError:
            continue
        site.handle_error = lambda *_: None
        server.Handler.log_message = lambda *_: None
        threading.Thread(target=site.serve_forever, daemon=True).start()
        return site
    raise SystemExit("no free port was found")


def main() -> int:
    parser = argparse.ArgumentParser(description="Read made-up books in a real browser with the engine that is pinned now")
    parser.add_argument("--page", type=Path, required=True, help="the built page of the library")
    parser.add_argument("--engines", type=Path, help="a folder that keeps downloaded engines")
    parser.add_argument("--graphics", choices=("software", "device"), default="software")
    parser.add_argument("--pictures", type=Path, help="a folder for screenshots")
    parser.add_argument("--parts", type=lambda text: text.split(","), default=list(PARTS), help="only these: " + ", ".join(PARTS) + ". The phone needs desktop and twoForms before it")
    args = parser.parse_args()
    if unknown := set(args.parts) - set(PARTS):
        parser.error("unknown parts: " + ", ".join(sorted(unknown)))
    chrome = os.environ.get("CHROME_PATH") or next((found for name in CHROMES if (found := shutil.which(name))), None)
    if not chrome:
        raise SystemExit("Chrome was not found")
    with tempfile.TemporaryDirectory(prefix="reader-check-", ignore_cleanup_errors=True) as place:
        home = Path(place)
        folder = install(args.engines.resolve() if args.engines else home / "engines")
        gone = upstream.missing(folder, ROOT / "babel" / "reader")
        for name in gone:
            print(f"not ok - the engine no longer has {name}, which our files use")
        if gone:
            return 1
        server = open_library(home, args.page, chrome)
        session, items = fill(server, args.parts)
        notebook = write_on_the_tablet(server, home, items["pdf"], items["printed"]) if {"tablet", "notebook"} & set(args.parts) else None
        server.READER.load(folder)
        translate_for(server)
        open_doors(server, items)
        lane = look_at_the_epubs(server, folder)
        sign = home / "print"
        threading.Thread(target=print_when, args=(sign, server, lane), daemon=True).start()
        line = find_lines(server, items["epub"]) if "beyond" in args.parts else None
        find_a_translation(server)
        place_of_a_line = read_the_pages(server, items["pdf"]) if "own" in args.parts else None
        if "own" in args.parts:
            find_works(server)
        design = home / "design"
        if "covers" in args.parts:
            threading.Thread(target=design_when, args=(design, server, items["txt"]), daemon=True).start()
        site = serve(server)
        setup = {
            "base": f"http://127.0.0.1:{site.server_address[1]}", "session": session, "items": items, "notebook": notebook, "line": line, "own": place_of_a_line, "chapters": CHAPTERS, "chrome": chrome,
            "profile": str(home / "profile"), "print": str(sign), "design": str(design), "graphics": args.graphics, "pictures": str(args.pictures.resolve()) if args.pictures else None, "parts": args.parts,
        }
        code = subprocess.run(["node", "--no-warnings", str(ROOT / "tools" / "reader_check.mjs"), json.dumps(setup)]).returncode
        lane.halt.set()
        lane.interrupt()
        site.shutdown()
        site.server_close()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
