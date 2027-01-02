from __future__ import annotations

import base64
import gzip
import hashlib
import json
import os
import posixpath
import re
import shutil
import threading
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable, Mapping, NamedTuple

import fsutil
from served_page import accepts_gzip

ROOT = Path(__file__).resolve().parent
COMMIT = "791256d493a0b40a3f3dea04e787083a612f6a06"
CONTENT = "2b5d754f9694856a3180681e1c38d6de068bf68ad5b584e33ec382e529a221b7"
ARCHIVES = "https://codeload.github.com/proclus381/folio/zip/"
OURS = (
    "reader/realm.js", "reader/source.js", "reader/pdf.js", "reader/painter.js", "reader/files.js", "reader/graphics.js", "reader/account.js", "reader/ledger.js",
    "reader/merge.js", "reader/forms.js", "reader/place.js", "reader/store.js", "reader/print.js", "reader/books.js", "reader/passage.js",
    "reader/change.js", "reader/frame.js", "reader/keys.js", "reader/parts.js", "reader/light.js", "reader/level.js", "reader/marks.js", "reader/bookmark.js", "reader/ribbon.js", "reader/silk.js", "reader/stay.js", "reader/relay.js", "reader/shelf.js",
    "reader/curves.js", "reader/fair.js", "reader/shapes.js", "reader/pen.js", "reader/nib.js", "reader/film.js", "reader/sheets.js", "reader/strips.js", "reader/tabs.js", "reader/tied.js", "reader/slip.js", "reader/lights.js", "reader/table.js", "reader/desk.js", "reader/tablet.js", "reader/glance.js", "reader/fringe.js", "reader/whole.js", "reader/tools.js", "reader/jacket.js", "reader/hand.js", "reader/hand.webp", "reader/prints.js", "reader/manuscript.js", "reader/labels.js", "reader/printed.js", "reader/repack.js", "reader/sorts.js", "reader/chinese.js", "reader/setter.js", "reader/numbers.js", "reader/quote.js", "reader/anchors.js", "reader/trail.js", "reader/tracer.js", "reader/links.js", "reader/rotate.js", "reader/pace.js", "reader/flow.js", "reader/lines.js", "reader/fit.js", "reader/measure.js", "reader/straight.js", "reader/typeface.js", "reader/visible.js", "reader/overprint.js", "reader/placed.js", "reader/wording.js", "reader/caps.js", "reader/signs.js", "reader/translate.js", "reader/witness.js", "reader/deeper.js", "reader/knobs.js", "reader/tongues.js", "reader/names.js", "reader/nameline.js", "reader/marking.js", "reader/xray.js", "reader/namecard.js", "reader/namelist.js", "reader/pearl.js", "reader/doors.js", "reader/published.js", "reader/excerpt.js", "reader/seek.js", "reader/beyond.js", "reader/own.js", "reader/about.js", "reader/boot.js", "reader/skin.css", "reader/LICENSE",
)
SOURCE = "https://github.com/proclus381/folio/tree/"
OUR_SOURCE = "https://github.com/itom123/swarmholler-AA/tree/main/babel/reader"
LICENCES = ("LICENSE", "COPYRIGHT")
MAIN = "js/main.js"
REPLACED = {"js/store.js": "library/store.js", "vendor/pdfjs/pdf.min.mjs": "library/pdf.js"}
IN_WORKERS = "vendor/pdfjs/pdf.min.mjs"
UNUSED = ("assets/catalogue/", "desktop/", ".github/", "icons/", ".nojekyll", "manifest.webmanifest", "sw.js")
TYPES = {
    ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".txt": "text/plain; charset=utf-8", ".md": "text/plain; charset=utf-8", ".webp": "image/webp", ".woff2": "font/woff2",
    ".ttf": "font/ttf", "": "text/plain; charset=utf-8",
}
PACKED = (".js", ".mjs", ".css", ".txt")
MOST_BYTES = 120_000_000
FETCH_SECONDS = 60
RETRY_SECONDS = (60, 300, 1800)
SPARE_SECONDS = 14 * 24 * 3600
KEEP = "private, max-age=31536000, immutable"
STYLE = re.compile(r"""<link\b(?=[^>]*\brel=["']stylesheet["'])[^>]*?\bhref=["']([\w./-]+)["']""")
IMPORT_MAP = re.compile(r"""<script\b[^>]*\btype=["']importmap["'][^>]*>(.*?)</script>""", re.S)
DECLARATION = re.compile(r"(?m)^(\s+[\w-]+\s*:[^;{}]*?)(?:\s*!important)?;$")
KEYFRAMES = re.compile(r"(@(?:keyframes|property)\b[^{]*\{(?:[^{}]*\{[^{}]*\})*[^{}]*\})")
IMPORT = re.compile(r"""(?:^|[;\n}])\s*(?:import|export)\b[^'"();]*?\bfrom\s*['"]([^'"]+)['"]|(?:^|[;\n}])\s*import\s*['"]([^'"]+)['"]""")


class Unavailable(Exception):
    pass


class File(NamedTuple):
    path: Path
    kind: str
    body: bytes | None = None

    def read(self) -> bytes:
        return self.path.read_bytes() if self.body is None else self.body


class Answer(NamedTuple):
    status: int
    body: bytes
    headers: dict[str, str]


def fetch(target: Path, commit: str) -> None:
    request = urllib.request.Request(ARCHIVES + commit, headers={"User-Agent": "library-reader"})
    with urllib.request.urlopen(request, timeout=FETCH_SECONDS) as answer, target.open("wb") as out:
        shutil.copyfileobj(answer, out, 1024 * 1024)


def wanted(name: str) -> bool:
    parts = name.split("/")
    safe = name and not re.search(r"[\\:\x00]", name) and not any(part in ("", ".", "..") for part in parts)
    return bool(safe) and not name.startswith(UNUSED)


def unpack(archive: Path, folder: Path) -> None:
    with zipfile.ZipFile(archive) as source:
        entries = [(entry, entry.filename.partition("/")[2]) for entry in source.infolist() if not entry.is_dir()]
        if sum(entry.file_size for entry, _ in entries) > MOST_BYTES:
            raise Unavailable("the engine is larger than expected")
        for entry, name in entries:
            if wanted(name):
                target = folder / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(source.read(entry))


def content_of(folder: Path) -> str:
    total = hashlib.sha256()
    for name in sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()):
        total.update(f"{name}\0{hashlib.sha256((folder / name).read_bytes()).hexdigest()}\n".encode())
    return total.hexdigest()


def pack(folder: Path) -> None:
    for path in [path for path in folder.rglob("*") if path.suffix in PACKED]:
        path.with_name(path.name + ".gz").write_bytes(gzip.compress(path.read_bytes(), mtime=0))


def install(home: Path, get: Callable[[Path, str], None] = fetch, commit: str = "", content: str = "") -> Path:
    commit, content = commit or COMMIT, content or CONTENT
    ready = home / commit[:12]
    if ready.is_dir():
        return ready
    home.mkdir(parents=True, exist_ok=True)
    with fsutil.staging(home, ".incoming-") as folder:
        archive, staged = folder / "engine.zip", folder / "engine"
        get(archive, commit)
        unpack(archive, staged)
        if content_of(staged) != content:
            raise Unavailable("the engine does not match its checksum")
        pack(staged)
        os.replace(staged, ready)
    return ready


def clear(home: Path, ready: Path) -> None:
    for old in home.iterdir():
        if old != ready and time.time() - old.stat().st_mtime > SPARE_SECONDS:
            shutil.rmtree(old, ignore_errors=True)


def bare_imports(source: str, folder: Path) -> dict[str, str]:
    found = IMPORT_MAP.search(source)
    listed = json.loads(found.group(1)).get("imports", {}) if found else {}
    return {name: to.removeprefix("./") for name, to in listed.items() if wanted(to.removeprefix("./")) and (folder / to).is_file()}


def modules(folder: Path, bare: Mapping[str, str], first: str = MAIN) -> list[str]:
    found: list[str] = []
    pending = [first]
    while pending:
        name = pending.pop(0)
        if name in found or not (folder / name).is_file():
            continue
        found.append(name)
        for match in IMPORT.finditer((folder / name).read_text(encoding="utf-8")):
            to = match.group(1) or match.group(2)
            pending.append(bare.get(to) or posixpath.normpath(posixpath.join(posixpath.dirname(name), to)))
    return found


def insist(styles: str) -> bytes:
    parts = KEYFRAMES.split(styles)
    return "".join(part if index % 2 else DECLARATION.sub(r"\1 !important;", part) for index, part in enumerate(parts)).encode()


def notice(folder: Path) -> str:
    terms = [name for name in LICENCES if (folder / name).is_file()]
    engine = f"Folio by proclus381, {SOURCE}{COMMIT}" + (f", see {' and '.join(terms)}" if terms else "")
    return f"<!-- This reader is made of {engine}, and of our own files in library/, {OUR_SOURCE}, GPL-3.0, see library/LICENSE. No warranty. -->"


def build_page(folder: Path) -> tuple[bytes, str]:
    source = (folder / "index.html").read_text(encoding="utf-8")
    body = re.search(r"(<body\b[^>]*>)(.*)</body>", source, re.S)
    if not body or 'id="stage"' not in body.group(2):
        raise Unavailable("the engine's page has changed")
    lost = [name for name in (MAIN, *REPLACED) if not (folder / name).is_file()]
    if lost:
        raise Unavailable("the engine has no " + ", ".join(lost))
    parts = re.sub(r"<script\b[^>]*>.*?</script>", "", body.group(2), flags=re.S).strip()
    bare = bare_imports(source, folder)
    imports = {**{name: f"./{to}" for name, to in bare.items()}, **{f"./{name}": f"./{ours}" for name, ours in REPLACED.items()}}
    import_map = json.dumps({"imports": imports}, separators=(",", ":"))
    styles = [name for name in STYLE.findall(source) if wanted(name) and (folder / name).is_file()]
    scripts = ["library/" + name.removeprefix("reader/") for name in OURS if name.endswith(".js")]
    scripts += [name + "?engine" if name in REPLACED else name for name in modules(folder, bare)]
    head = [
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no, viewport-fit=cover">',
        '<meta name="theme-color" content="#eef0f3">',
        "<title>Reader</title>",
        *(f'<link rel="preload" href="{name}" as="style">' for name in ("library/skin.css", *styles)),
        '<style>@layer ours, components, engine;@import url("library/skin.css") layer(ours);' + "".join(f'@import url("{name}") layer(engine);' for name in styles) + "</style>",
        f'<script type="importmap">{import_map}</script>',
        *(f'<link rel="modulepreload" href="{name}">' for name in scripts),
        *(f'<link rel="preload" href="fonts/{path.name}" as="font" type="font/woff2" crossorigin>' for path in sorted((folder / "fonts").glob("*.woff2"))),
    ]
    page = "\n".join(['<!doctype html>', notice(folder), '<html lang="en">', "<head>", *head, "</head>", body.group(1), parts,
                      '<script type="module" src="library/boot.js"></script>', "</body>", "</html>", ""])
    mark = base64.b64encode(hashlib.sha256(import_map.encode()).digest()).decode()
    policy = "; ".join((
        "default-src 'none'", f"script-src 'self' 'sha256-{mark}' 'wasm-unsafe-eval'", "style-src 'self' 'unsafe-inline'",
        "img-src 'self' blob: data:", "font-src 'self' blob: data:", "connect-src 'self' blob: data:", "worker-src 'self' blob:",
        "base-uri 'none'", "form-action 'none'", "frame-ancestors 'self'",
    ))
    return page.encode(), policy


def stand_in(name: str) -> bytes:
    return f"export * from '{posixpath.relpath(REPLACED[name], posixpath.dirname(name))}'\n".encode()


class ReaderEngine:
    def __init__(self) -> None:
        self.version: str | None = None
        self._files: dict[str, File] = {}
        self._page = b""
        self._policy = ""
        self._in_workers: File | None = None

    def start(self, home: Path) -> None:
        if os.environ.get("BABEL_READER", "1") != "0":
            threading.Thread(target=self._run, args=(home,), name="reader-engine", daemon=True).start()

    def _run(self, home: Path) -> None:
        tries = 0
        while True:
            try:
                folder = install(home)
                self.load(folder)
                clear(home, folder)
                print(f"the reader is ready: {self.version}", flush=True)
                return
            except Exception as error:
                print(f"the reader is not ready: {type(error).__name__}: {error}", flush=True)
            time.sleep(RETRY_SECONDS[min(tries, len(RETRY_SECONDS) - 1)])
            tries += 1

    def load(self, folder: Path) -> None:
        paths = {path.relative_to(folder).as_posix(): path for path in folder.rglob("*") if path.is_file() and path.suffix != ".gz"}
        paths |= {"library/" + name.removeprefix("reader/"): ROOT / name for name in OURS}
        self._files = {name: File(path, TYPES.get(path.suffix, "application/octet-stream")) for name, path in paths.items() if name != "index.html"}
        skin = self._files["library/skin.css"]
        self._files["library/skin.css"] = skin._replace(body=insist(skin.path.read_text(encoding="utf-8")))
        self._in_workers = self._files[REPLACED[IN_WORKERS]]._replace(body=stand_in(IN_WORKERS))
        self._page, self._policy = build_page(folder)
        ours = hashlib.sha256(self._page + self._policy.encode() + b"".join((ROOT / name).read_bytes() for name in OURS)).hexdigest()
        self.version = f"{COMMIT[:7]}-{ours[:10]}"

    def answer(self, address: str, headers: Mapping[str, str]) -> Answer | None:
        path, _, query = address.partition("?")
        version, _, name = path.partition("/")
        file = self._files.get(name)
        if name == IN_WORKERS and version == self.version and query != "engine":
            file = self._in_workers
        same_engine = file and not name.startswith("library/") and version.partition("-")[0] == COMMIT[:7]
        if not self.version or not (same_engine or version == self.version and (file or name == "")):
            return None
        shared = {"Cache-Control": KEEP, "Content-Security-Policy": self._policy, "ETag": f'"{version}"', "Vary": "Accept-Encoding"}
        if headers.get("If-None-Match"):
            return Answer(304, b"", shared)
        shared["Content-Type"] = file.kind if file else "text/html; charset=utf-8"
        if not accepts_gzip(headers) or file and file.path.suffix not in PACKED:
            return Answer(200, file.read() if file else self._page, shared)
        ready = file.path.with_name(file.path.name + ".gz") if file else None
        body = ready.read_bytes() if ready and ready.is_file() else gzip.compress(file.read() if file else self._page, 6)
        return Answer(200, body, {**shared, "Content-Encoding": "gzip"})
