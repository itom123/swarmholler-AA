from __future__ import annotations

import base64
import gzip
import hashlib
import json
import os
import posixpath
import re
import shutil
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable, Mapping, NamedTuple

from served_page import accepts_gzip

ROOT = Path(__file__).resolve().parent
COMMIT = "ae8382f4341954528b775c9c6b29b1dff82cd0b4"
ARCHIVE = f"https://codeload.github.com/proclus381/folio/zip/{COMMIT}"
CONTENT = "6d1bd7c0f42141e419985456718eb5c685af6ba27ea409c0544b5a3bd8807eb8"
OURS = (
    "reader/realm.js", "reader/source.js", "reader/pdf.js", "reader/files.js", "reader/graphics.js", "reader/place.js", "reader/store.js",
    "reader/books.js", "reader/boot.js", "reader/skin.css",
)
REPLACED = {"js/store.js": "library/store.js", "vendor/pdfjs/pdf.min.mjs": "library/pdf.js"}
UNUSED = ("assets/catalogue/", "icons/", ".nojekyll", "manifest.webmanifest", "sw.js")
TYPES = {
    ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".txt": "text/plain; charset=utf-8", ".md": "text/plain; charset=utf-8", ".webp": "image/webp", ".woff2": "font/woff2",
    ".ttf": "font/ttf",
}
PACKED = (".js", ".mjs", ".css", ".txt")
MOST_BYTES = 120_000_000
FETCH_SECONDS = 60
RETRY_SECONDS = (60, 300, 1800)
KEEP = "private, max-age=31536000, immutable"
IMPORT = re.compile(r"""(?:^|[;\n}])\s*(?:import|export)\b[^'"();]*?\bfrom\s*['"]([^'"]+)['"]|(?:^|[;\n}])\s*import\s*['"]([^'"]+)['"]""")


class Unavailable(Exception):
    pass


class File(NamedTuple):
    path: Path
    kind: str


class Answer(NamedTuple):
    status: int
    body: bytes
    headers: dict[str, str]


def fetch(target: Path) -> None:
    request = urllib.request.Request(ARCHIVE, headers={"User-Agent": "library-reader"})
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


def install(home: Path, get: Callable[[Path], None] = fetch) -> Path:
    ready = home / COMMIT[:12]
    if ready.is_dir():
        return ready
    home.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".incoming-", dir=home) as folder:
        archive, staged = Path(folder) / "engine.zip", Path(folder) / "engine"
        get(archive)
        unpack(archive, staged)
        if content_of(staged) != CONTENT:
            raise Unavailable("the engine does not match its checksum")
        pack(staged)
        os.replace(staged, ready)
    for old in home.iterdir():
        if old != ready:
            shutil.rmtree(old, ignore_errors=True)
    return ready


def modules(folder: Path, first: str = "js/main.js") -> list[str]:
    found: list[str] = []
    pending = [first]
    while pending:
        name = pending.pop(0)
        if name in found or not (folder / name).is_file():
            continue
        found.append(name)
        for match in IMPORT.finditer((folder / name).read_text(encoding="utf-8")):
            to = match.group(1) or match.group(2)
            pending.append("vendor/three/three.module.min.js" if to == "three" else posixpath.normpath(posixpath.join(posixpath.dirname(name), to)))
    return found


def build_page(folder: Path) -> tuple[bytes, str]:
    source = (folder / "index.html").read_text(encoding="utf-8")
    body = re.search(r"(<body\b[^>]*>)(.*)</body>", source, re.S)
    if not body or 'id="stage"' not in body.group(2):
        raise Unavailable("the engine's page has changed")
    parts = re.sub(r"<script\b[^>]*>.*?</script>", "", body.group(2), flags=re.S).strip()
    imports = {"three": "./vendor/three/three.module.min.js", **{f"./{name}": f"./{ours}" for name, ours in REPLACED.items()}}
    import_map = json.dumps({"imports": imports}, separators=(",", ":"))
    scripts = ["library/" + name.removeprefix("reader/") for name in OURS if name.endswith(".js")]
    scripts += [name + "?engine" if name in REPLACED else name for name in modules(folder)]
    head = [
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no, viewport-fit=cover">',
        '<meta name="theme-color" content="#eef0f3">',
        "<title>Reader</title>",
        '<link rel="stylesheet" href="css/app.css">',
        '<link rel="stylesheet" href="library/skin.css">',
        f'<script type="importmap">{import_map}</script>',
        *(f'<link rel="modulepreload" href="{name}">' for name in scripts),
        *(f'<link rel="preload" href="fonts/{path.name}" as="font" type="font/woff2" crossorigin>' for path in sorted((folder / "fonts").glob("*.woff2"))),
    ]
    page = "\n".join(['<!doctype html>', '<html lang="en">', "<head>", *head, "</head>", body.group(1), parts,
                      '<script type="module" src="library/boot.js"></script>', "</body>", "</html>", ""])
    mark = base64.b64encode(hashlib.sha256(import_map.encode()).digest()).decode()
    policy = "; ".join((
        "default-src 'none'", f"script-src 'self' 'sha256-{mark}' 'wasm-unsafe-eval'", "style-src 'self' 'unsafe-inline'",
        "img-src 'self' blob: data:", "font-src 'self' blob: data:", "connect-src 'self' blob: data:", "worker-src 'self' blob:",
        "base-uri 'none'", "form-action 'none'", "frame-ancestors 'self'",
    ))
    return page.encode(), policy


class ReaderEngine:
    def __init__(self) -> None:
        self.version: str | None = None
        self._files: dict[str, File] = {}
        self._page = b""
        self._policy = ""

    def start(self, home: Path) -> None:
        if os.environ.get("BABEL_READER", "1") != "0":
            threading.Thread(target=self._run, args=(home,), name="reader-engine", daemon=True).start()

    def _run(self, home: Path) -> None:
        tries = 0
        while True:
            try:
                self.load(install(home))
                print(f"the reader is ready: {self.version}", flush=True)
                return
            except (OSError, Unavailable, zipfile.BadZipFile) as error:
                print(f"the reader is not ready: {type(error).__name__}: {error}", flush=True)
            time.sleep(RETRY_SECONDS[min(tries, len(RETRY_SECONDS) - 1)])
            tries += 1

    def load(self, folder: Path) -> None:
        paths = {path.relative_to(folder).as_posix(): path for path in folder.rglob("*") if path.is_file() and path.suffix != ".gz"}
        paths |= {"library/" + name.removeprefix("reader/"): ROOT / name for name in OURS}
        self._files = {name: File(path, TYPES.get(path.suffix, "application/octet-stream")) for name, path in paths.items() if name != "index.html"}
        self._page, self._policy = build_page(folder)
        ours = hashlib.sha256(self._page + self._policy.encode() + b"".join((ROOT / name).read_bytes() for name in OURS)).hexdigest()
        self.version = f"{COMMIT[:7]}-{ours[:10]}"

    def answer(self, address: str, headers: Mapping[str, str]) -> Answer | None:
        version, _, name = address.partition("/")
        file = self._files.get(name)
        same_engine = file and not name.startswith("library/") and version.partition("-")[0] == COMMIT[:7]
        if not self.version or not (same_engine or version == self.version and (file or name == "")):
            return None
        shared = {"Cache-Control": KEEP, "Content-Security-Policy": self._policy, "ETag": f'"{version}"', "Vary": "Accept-Encoding"}
        if headers.get("If-None-Match"):
            return Answer(304, b"", shared)
        shared["Content-Type"] = file.kind if file else "text/html; charset=utf-8"
        if not accepts_gzip(headers) or file and file.path.suffix not in PACKED:
            return Answer(200, file.path.read_bytes() if file else self._page, shared)
        ready = file.path.with_name(file.path.name + ".gz") if file else None
        body = ready.read_bytes() if ready and ready.is_file() else gzip.compress(file.path.read_bytes() if file else self._page, 6)
        return Answer(200, body, {**shared, "Content-Encoding": "gzip"})
