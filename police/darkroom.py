from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
STAND = Path(__file__).with_name("stand.py")
START_SECONDS, PAGE_SECONDS = 90, 100
KEPT_ENVIRONMENT = ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "PATH", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "LANG", "CHROME_PATH")
FORMS = ("pdf", "epub")
UNSEEN = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}


class Unseen(RuntimeError):
    pass


def library_data() -> Path:
    return Path(os.environ.get("BABEL_DATA_DIR") or ROOT / "babel" / "data").resolve()


def library_page(tree: Path) -> Path:
    built = Path(os.environ.get("BABEL_PAGE") or ROOT.parent / "swarmholler-release" / "pages" / "babel" / "index.html")
    return built if built.is_file() else tree / "babel" / "frontend" / "dist-live" / "index.html"


def reading_room() -> Path:
    if str(ROOT / "babel") not in sys.path:
        sys.path.append(str(ROOT / "babel"))
    from reading_room import DEFAULT_READING_ROOM_ROOT

    return DEFAULT_READING_ROOM_ROOT


def stored_at(key: str) -> Path:
    root, name = (reading_room(), key.removeprefix("reading-room/")) if key.startswith("reading-room/") else (library_data() / "vault", key)
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()):
        raise Unseen("the book is outside the library")
    return path


def book_of(page: dict[str, Any]) -> dict[str, str]:
    if page.get("path"):
        path = Path(page["path"])
        return {"file": str(path), "extension": path.suffix.lower().lstrip("."), "sha256": page["sha256"]}
    with closing(sqlite3.connect(f"file:{(library_data() / 'user-library.sqlite3').as_posix()}?mode=ro", uri=True)) as library:
        found = library.execute("SELECT storage_key,extension,sha256 FROM item_files WHERE item_id=? OR sha256=? ORDER BY item_id=? DESC, sha256=? DESC", (page.get("item"), page["sha256"], page.get("item"), page["sha256"])).fetchone()
    if not found:
        raise Unseen("the book is no longer in the library")
    return {"file": str(stored_at(found[0])), "extension": found[1].lower(), "sha256": found[2]}


def asked(page: dict[str, Any], out: Path, words: str) -> dict[str, Any]:
    book = book_of(page)
    if book["extension"] not in FORMS or not Path(book["file"]).is_file():
        raise Unseen("the darkroom opens only a PDF or an EPUB that is there")
    kept = library_data() / "translations" / book["sha256"][:2] / book["sha256"]
    return {
        **book, "page": int(page["page"]), "to": page["to"], "layout": page.get("layout") or "place", "shape": page.get("shape") or "desk",
        "kept": str(kept) if words == "kept" and kept.is_dir() else None, "out": str(out.resolve()),
    }


def end(process: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, check=False, **UNSEEN)
    process.kill()


def expose(tree: Path, pages: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    with tempfile.TemporaryDirectory(prefix="darkroom-", ignore_cleanup_errors=True) as home:
        environment = {name: value for name, value in os.environ.items() if name.upper() in KEPT_ENVIRONMENT} | {"PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1", "TMP": home, "TEMP": home, "TMPDIR": home}
        job = {"tree": str(tree.resolve()), "home": home, "page": str(library_page(tree).resolve()), "engines": str(library_data() / "reader"), "faces": str(library_data() / "typefaces"), "pages": list(pages)}
        process = subprocess.Popen([sys.executable, "-B", str(STAND)], cwd=home, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **UNSEEN)
        try:
            said, trouble = process.communicate(json.dumps(job).encode(), timeout=START_SECONDS + PAGE_SECONDS * len(pages))
        except subprocess.TimeoutExpired as late:
            raise Unseen("the darkroom did not finish in time") from late
        finally:
            if process.poll() is None:
                end(process)
                process.wait()
    if process.returncode:
        raise Unseen(trouble.decode(errors="replace").strip()[-600:] or "the darkroom stopped")
    return json.loads(said.decode().splitlines()[-1])


def develop_many(tree: Path, pages: Sequence[dict[str, Any]], folder: Path, words: str = "kept") -> list[dict[str, Any]]:
    folder.mkdir(parents=True, exist_ok=True)
    made: list[dict[str, Any]] = [{} for _ in pages]
    ready = []
    for at, page in enumerate(pages):
        try:
            ready.append((at, asked(page, folder / f"{at}.jpg", words)))
        except (Unseen, OSError, sqlite3.Error) as trouble:
            made[at] = {"numbers": None, "errors": [f"{type(trouble).__name__}: {trouble}"], "seconds": 0.0}
    for (at, _), answer in zip(ready, expose(Path(tree), [one for _, one in ready]) if ready else []):
        made[at] = answer
    return made


def develop(tree: Path, page: dict[str, Any], out: Path, words: str = "kept") -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="developed-", ignore_cleanup_errors=True) as folder:
        made = develop_many(tree, [page], Path(folder), words)[0]
        out.parent.mkdir(parents=True, exist_ok=True)
        for kind in (".jpg", ".json"):
            if (Path(folder) / f"0{kind}").is_file():
                shutil.copyfile(Path(folder) / f"0{kind}", out.with_suffix(kind))
    return made
