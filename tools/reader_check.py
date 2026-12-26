#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import io
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import reader_upstream as upstream

CHROMES = (
    "google-chrome-stable", "google-chrome", "chromium", "chrome",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
)
WORDS = "harbour lantern orchard quarry meridian tide granite almanac causeway thicket ember belfry compass window letter winter paper garden river stone".split()
BOOKS = {"pdf": ("Notes on the Harbour", "Ines Varga"), "epub": ("Reading the Orchard", "Priya Raman"), "txt": ("The Quiet Quarry", "Tobias Achterberg")}
CHAPTERS = 5
DOWNLOADS = 3
PORTS = range(20000, 32000)


def paragraphs(chance: random.Random, count: int) -> list[str]:
    return [" ".join(" ".join(chance.choices(WORDS, k=11)).capitalize() + "." for _ in range(5)) for _ in range(count)]


def made_up_pdf(title: str, author: str, chance: random.Random) -> bytes:
    pages = CHAPTERS * 8
    first = 5
    contents, chapters = [], range(CHAPTERS)
    for page in range(pages):
        lines = [f"BT /F1 20 Tf 60 570 Td ({title if page == 0 else f'Chapter {page // 8 + 1}'}) Tj ET"] if page % 8 == 0 else []
        lines += [f"BT /F1 11 Tf 60 {530 - 16 * n} Td ({line[:62]}) Tj ET" for n, line in enumerate(paragraphs(chance, 28))]
        contents.append(zlib.compress("\n".join(lines).encode()))
    marks = first + 2 * pages
    parts = [
        b"<< /Type /Catalog /Pages 2 0 R /Outlines 4 0 R >>",
        f"<< /Type /Pages /Count {pages} /Kids [{' '.join(f'{first + 2 * n} 0 R' for n in range(pages))}] >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Times-Roman >>",
        f"<< /Type /Outlines /First {marks} 0 R /Last {marks + CHAPTERS - 1} 0 R /Count {CHAPTERS} >>".encode(),
    ]
    for n, data in enumerate(contents):
        parts.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 432 648] /Resources << /Font << /F1 3 0 R >> >> /Contents {first + 2 * n + 1} 0 R >>".encode())
        parts.append(f"<< /Filter /FlateDecode /Length {len(data)} >>\nstream\n".encode() + data + b"\nendstream")
    for n in chapters:
        beside = (f" /Prev {marks + n - 1} 0 R" if n else "") + (f" /Next {marks + n + 1} 0 R" if n + 1 < CHAPTERS else "")
        parts.append(f"<< /Title (Chapter {n + 1}) /Parent 4 0 R /Dest [{first + 16 * n} 0 R /Fit]{beside} >>".encode())
    parts.append(f"<< /Title ({title} by hand) /Author ({author}) >>".encode())
    out, places = io.BytesIO(), []
    out.write(b"%PDF-1.5\n")
    for n, part in enumerate(parts, 1):
        places.append(out.tell())
        out.write(b"%d 0 obj\n%s\nendobj\n" % (n, part))
    start = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(parts) + 1) + b"".join(b"%010d 00000 n \n" % place for place in places))
    out.write(b"trailer\n<< /Size %d /Root 1 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(parts) + 1, len(parts), start))
    return out.getvalue()


def made_up_epub(title: str, author: str, chance: random.Random) -> bytes:
    names = [f"c{n + 1}" for n in range(CHAPTERS)]
    items = "".join(f'<item id="{name}" href="{name}.xhtml" media-type="application/xhtml+xml"/>' for name in names)
    points = "".join(f'<li><a href="{name}.xhtml">Chapter {n}</a></li>' for n, name in enumerate(names, 1))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as book:
        book.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")
        book.writestr("META-INF/container.xml", '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="b.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        book.writestr("b.opf", (
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">made-up</dc:identifier>'
            f'<dc:title>{title}</dc:title><dc:creator>{author}</dc:creator><dc:language>en</dc:language></metadata><manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
            f'{items}</manifest><spine>{"".join(f"""<itemref idref="{name}"/>""" for name in names)}</spine></package>'))
        book.writestr("nav.xhtml", f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><body><nav epub:type="toc"><ol>{points}</ol></nav></body></html>')
        for n, name in enumerate(names, 1):
            text = "".join(f"<p>{part}</p>" for part in paragraphs(chance, 24))
            book.writestr(f"{name}.xhtml", f'<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Chapter {n}</title></head><body><h1>Chapter {n}</h1>{text}</body></html>')
    return out.getvalue()


def made_up_text(title: str, author: str, chance: random.Random) -> bytes:
    chapters = [f"CHAPTER {n + 1}\n\n" + "\n\n".join(paragraphs(chance, 16)) for n in range(CHAPTERS)]
    return "\n\n".join([title, f"by {author}", *chapters]).encode()


def open_library(home: Path, page: Path):
    os.environ.update(
        BABEL_DATA_DIR=str(home / "data"), BABEL_READING_ROOM_ROOT=str(home / "room"), BABEL_PAGE=str(page.resolve()), BABEL_MAIL_TRANSPORT="console",
        BABEL_LEGACY_ORIGIN="http://127.0.0.1:9", BABEL_PUBLIC_ORIGIN="http://127.0.0.1")
    for folder in ("data", "room"):
        (home / folder).mkdir()
    spec = importlib.util.spec_from_file_location("babel_reader_check", ROOT / "babel" / "server.py")
    server = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = server
    spec.loader.exec_module(server)
    server.init_db()
    return server


def fill(server) -> tuple[str, dict[str, dict[str, str]]]:
    chance, items = random.Random(7), {}
    make = {"pdf": made_up_pdf, "epub": made_up_epub, "txt": made_up_text}
    with server.db() as conn:
        conn.execute("INSERT INTO users(id,username,email,display_name,password_hash,role,status) VALUES(1,'reader','reader@example.invalid','Mira Solberg','-','member','active')")
        for kind, (title, author) in BOOKS.items():
            item, data = str(uuid.UUID(int=chance.getrandbits(128), version=4)), make[kind](title, author, chance)
            key = f"uploads/{item}/original.{kind}"
            (server.VAULT / key).parent.mkdir(parents=True)
            (server.VAULT / key).write_bytes(data)
            conn.execute("INSERT INTO items(id,owner_id,kind,title,authors,visibility,metadata_state) VALUES(?,1,'book',?,?,'public','ready')", (item, title, json.dumps([author])))
            conn.execute(
                "INSERT INTO item_files(id,item_id,storage_key,original_filename,extension,mime_type,size_bytes,sha256) VALUES(?,?,?,?,?,?,?,?)",
                (str(uuid.uuid4()), item, key, f"made-up.{kind}", kind, server.MIME_BY_EXT.get(kind, "text/plain"), len(data), hashlib.sha256(data).hexdigest()))
            items[kind] = {"id": item, "title": title, "author": author}
        session = server.make_session(conn, 1)
        conn.commit()
    return session, items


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
    args = parser.parse_args()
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
        server = open_library(home, args.page)
        session, items = fill(server)
        server.READER.load(folder)
        site = serve(server)
        setup = {
            "base": f"http://127.0.0.1:{site.server_address[1]}", "session": session, "items": items, "chapters": CHAPTERS, "chrome": chrome,
            "profile": str(home / "profile"), "graphics": args.graphics, "pictures": str(args.pictures.resolve()) if args.pictures else None,
        }
        code = subprocess.run(["node", "--no-warnings", str(ROOT / "tools" / "reader_check.mjs"), json.dumps(setup)]).returncode
        site.shutdown()
        site.server_close()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
