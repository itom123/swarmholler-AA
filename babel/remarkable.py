from __future__ import annotations

import contextlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
import uuid
import zipfile
from datetime import datetime
from pathlib import Path

import server  # isort: skip
import beta
import book_text
import catalogue
import notices
import ocr_engine
import original_pages
import plain_title
import published
import reading_shelf
import traffic
import vault
from watchdog import Watched

READER = server.ROOT / "book_text.py"
CHOSEN = "收录"
LOOK_SECONDS = 60
STILL_SECONDS = 90
END_BYTES = 4096
UNFINISHED_SECONDS = 3 * 24 * 3600
READ_SECONDS = 300
RETRY_SECONDS = 600
MAX_ATTEMPTS = 3
NOTICE_SECONDS = 600
MOST_COMPARED = 40
LIKE_TITLE = 0.6
SHORT_PAGES = 80
SAME_TEXT = 0.3
PART_TEXT = 0.5
WHOLE_TEXT = 0.85
SHORT_LETTERS = 150_000
FEW_PASSAGES = 8
FEW_LETTERS = 2000
SAME_LENGTH = 0.03
FRONT_TEXT = 0.75
OTHER_TEXT = 0.1
FRONT_LETTERS = 400
UNREAD_SECONDS = 60
PART_OF_BOOK = 0.3
SETTLED = ("ready", "review", "failed", "draft")
PART = re.compile(r"(?i)\b(?:excerpts?|extracts?|chapters?|ch\s?\d+|pages from|pp?[.\s]*\d+)\b")
NUMBER = re.compile(r"(?i)\b(?:vol(?:ume)?|band|bd|tome|part|book|issue|no|[ivxl]+)\b|\d+|第[\d一二三四五六七八九十]+[卷册冊]|[上中下]$")


UNUSABLE = (OSError, ValueError, RecursionError)
OVER_WIFI = ".over-wifi"
MOST_NAME = 1000


class Gone(Exception):
    pass


class Unread(Exception):
    pass


def folders() -> list[Path]:
    chosen = [os.environ.get(name, "") for name in ("BABEL_REMARKABLE", "BABEL_REMARKABLE_ALSO")]
    return [Path(one) for one in chosen if one and one != "0"] if chosen[0] and chosen[0] != "0" else []


def is_on() -> bool:
    return bool(folders()) and ocr_engine.supported()


def described_in(roots: list[Path]) -> dict[str, dict]:
    found = {}
    for root in reversed(roots):
        found.update(described(root))
    return found


def home_of(roots: list[Path], name: str) -> Path:
    return next((root for root in roots if file_of(root, name)), roots[0])


def described(root: Path) -> dict[str, dict]:
    found = {}
    for path in root.glob("*.metadata"):
        with contextlib.suppress(*UNUSABLE):
            said = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(said, dict):
                found[path.stem] = said
    return found


def kind_of(root: Path, name: str) -> str | None:
    with contextlib.suppress(*UNUSABLE):
        said = json.loads((root / f"{name}.content").read_text(encoding="utf-8"))
        return said.get("fileType") if isinstance(said, dict) else None
    return None


def file_of(root: Path, name: str) -> Path | None:
    epub, pdf = root / f"{name}.epub", root / f"{name}.pdf"
    if epub.is_file():
        return epub
    return pdf if pdf.is_file() and kind_of(root, name) == "pdf" else None


def is_whole(path: Path) -> bool:
    with path.open("rb") as stream:
        if path.suffix.lower() == ".epub":
            return zipfile.is_zipfile(stream)
        stream.seek(max(0, path.stat().st_size - END_BYTES))
        return b"%%EOF" in stream.read()


def changed_at(path: Path) -> float:
    found = path.stat()
    return max(found.st_mtime, found.st_ctime)


def is_newer(path: Path, stamp: str | None) -> bool:
    return bool(stamp) and changed_at(path) > datetime.fromisoformat(stamp).timestamp()


def is_live(said: dict) -> bool:
    return said.get("type") == "DocumentType" and not said.get("deleted") and said.get("parent") != "trash"


def is_chosen(name: str, known: dict[str, dict]) -> bool:
    seen = set()
    while (name := str((known.get(name) or {}).get("parent") or "")) and name not in seen:
        seen.add(name)
        if str((known.get(name) or {}).get("visibleName") or "").strip() == CHOSEN:
            return True
    return False


def look(conn: sqlite3.Connection, roots: list[Path]) -> int:
    if not roots[0].is_dir():
        return 0
    known = described_in(roots)
    rows = {row["id"]: row for row in conn.execute("SELECT id, status, is_chosen, finished_at FROM remarkable_documents")}
    now, is_first, new = server.now_iso(), not rows, 0
    for name, said in known.items():
        path = file_of(home_of(roots, name), name) if is_live(said) else None
        if path is None:
            continue
        chosen = is_chosen(name, known)
        if name not in rows:
            status = "known" if is_first and not chosen else "waiting"
            conn.execute("INSERT INTO remarkable_documents(id,status,is_chosen,available_at,created_at) VALUES(?,?,?,?,?)", (name, status, chosen, now, now))
            new += status == "waiting"
        elif rows[name]["status"] == "gone" or rows[name]["status"] == "left_out" and is_newer(path, rows[name]["finished_at"]):
            conn.execute("UPDATE remarkable_documents SET status='waiting', attempts=0, available_at=? WHERE id=?", (now, name))
            new += 1
        elif chosen and not rows[name]["is_chosen"]:
            conn.execute(
                "UPDATE remarkable_documents SET is_chosen=1, attempts=0, available_at=?, status=CASE WHEN status IN ('known','left_out') THEN 'waiting' ELSE status END WHERE id=?", (now, name))
            new += rows[name]["status"] in ("known", "left_out")
        elif not chosen and rows[name]["is_chosen"]:
            conn.execute("UPDATE remarkable_documents SET is_chosen=0 WHERE id=?", (name,))
    conn.commit()
    return new


def settle(conn: sqlite3.Connection, name: str, status: str, reason: str | None = None, item_id: str | None = None) -> None:
    conn.execute(
        "UPDATE remarkable_documents SET status=?1, reason=?2, item_id=COALESCE(?3,item_id), text=CASE WHEN ?1='added' THEN text ELSE '' END, attempts=0, finished_at=?4 WHERE id=?5",
        (status, reason and reason[:300], item_id, server.now_iso(), name))
    conn.commit()


def try_later(conn: sqlite3.Connection, row: sqlite3.Row, reason: str, seconds: float = RETRY_SECONDS, counted: bool = True) -> None:
    if counted and row["attempts"] + 1 >= MAX_ATTEMPTS:
        settle(conn, row["id"], "taken" if row["status"] == "added" else "left_out", reason)
        return
    conn.execute("UPDATE remarkable_documents SET attempts=attempts+?, reason=?, available_at=? WHERE id=?", (counted, reason[:300], server.iso_after(seconds=seconds), row["id"]))
    conn.commit()


def next_row(conn: sqlite3.Connection, status: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM remarkable_documents WHERE status=? AND available_at<=? ORDER BY created_at, id LIMIT 1", (status, server.now_iso())).fetchone()


def file_name(title: str, ending: str) -> str:
    return server.clean_filename(f"{re.sub(r'[\\/:]', '_', title)[:180].strip(' .')}.{ending}")


def first_title(shown: str) -> str:
    return plain_title.plain(re.sub(r"(?i)(?:\.(?:pdf|epub))+$", "", " ".join(shown.split())).replace("_", " "))[0] or "Untitled"


def authors_in(conn: sqlite3.Connection) -> set[tuple[str, str]]:
    return published.names_of([name for row in conn.execute("SELECT authors FROM items WHERE deleted_at IS NULL") for name in json.loads(row["authors"] or "[]")])


def add(conn: sqlite3.Connection, user: sqlite3.Row, name: str, said: dict, source: Path) -> vault.Kept:
    item_id, shown = str(uuid.uuid4()), shown_name(said)
    ending = source.suffix.lower().lstrip(".")
    with vault.arriving(server, item_id) as path:
        with source.open("rb") as stream:
            file = vault.write(path, iter(lambda: stream.read(vault.BLOCK_BYTES), b""))
        extra = {"hue": vault.colour(file.sha256), "source": "remarkable", "remarkable_id": name, "original_filename": shown[:300]}
        if source.with_suffix(OVER_WIFI).exists():
            extra["route"] = "wifi"
        values = {"kind": "book", "title": first_title(shown), "authors": "[]", "extra": json.dumps(extra, ensure_ascii=False)}
        return vault.store(server, conn, user, item_id, file, file_name(shown.strip().removesuffix(f".{ending}"), ending), values, by="remarkable")


def numbers(title: str | None) -> list[str]:
    return sorted(found.group().casefold() for found in NUMBER.finditer(str(title or "")))


def near(one: int | None, two: int | None) -> bool:
    return bool(one and two) and any(abs(one - two * times) <= SAME_LENGTH * max(one, two * times) for times in (0.5, 1, 2))


def title_words(title: str | None) -> set[str]:
    return {word for word in catalogue.words(title) - published.SMALL_WORDS if len(word) > 1}


def looks_alike(ours: set[str], theirs: set[str]) -> bool:
    shared = len(ours & theirs)
    return shared >= 1 and shared >= LIKE_TITLE * min(len(ours), len(theirs))


def candidates(conn: sqlite3.Connection, item: sqlite3.Row, pages: int) -> list[sqlite3.Row]:
    names, words = catalogue.surnames(json.loads(item["authors"] or "[]")), title_words(item["title"])
    of_journal, found = title_words(item["journal_name"]), []
    rows = conn.execute(
        "SELECT i.*, f.storage_key, f.extension, f.page_count, f.sha256 FROM items i JOIN item_files f ON f.item_id=i.id "
        "WHERE i.deleted_at IS NULL AND i.id<>? AND (i.owner_id=? OR i.visibility='public') AND f.extension IN ('pdf','epub')", (item["id"], item["owner_id"]))
    for row in rows:
        theirs = title_words(f"{row['title']} {row['subtitle'] or ''}")
        is_theirs = bool(names & catalogue.surnames(json.loads(row["authors"] or "[]")))
        if item["isbn"] and item["isbn"] == row["isbn"]:
            found.append((0, 0, row))
        elif looks_alike(words, theirs) or of_journal and looks_alike(of_journal, theirs):
            found.append((1 if is_theirs else 2, -len(words & theirs), row))
        elif is_theirs and (pages <= SHORT_PAGES or words & theirs):
            found.append((3, -(row["page_count"] or 0), row))
    return [row for _, _, row in sorted(found, key=lambda one: one[:2])[:MOST_COMPARED]]


class Reader:
    def __init__(self, data: Path):
        self.data = data
        self.child: subprocess.Popen | None = None

    def ask(self, task: str, path: Path, wanted: list[str] | None = None) -> dict:
        library = ocr_engine.install(self.data / "ocr") / "pdfium"
        exe = Path(sys.executable)
        console = exe.with_name("python.exe")
        child = self.child = subprocess.Popen(
            [str(console if console.is_file() else exe), "-I", "-B", str(READER), str(library), task, server._long_path(path)],
            env={**ocr_engine.bare_environment(), "PYTHONIOENCODING": "utf-8"}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=ocr_engine.hidden())
        job = 0
        try:
            job = ocr_engine.end_with_this_process(child, stay_low=True) if os.name == "nt" else 0
            said, trouble = child.communicate(json.dumps(wanted or []).encode("utf-8"), timeout=READ_SECONDS)
        finally:
            self.interrupt()
            child.wait(20)
            if job:
                ocr_engine.close_job(job)
            self.child = None
        if child.returncode or not said:
            raise ValueError(f"the file cannot be read: {trouble[-200:].decode('utf-8', 'replace')}")
        return json.loads(said)

    def interrupt(self) -> None:
        if child := self.child:
            with contextlib.suppress(OSError):
                child.kill()


def work_of(row: sqlite3.Row) -> dict:
    return {"title": row["title"], "subtitle": row["subtitle"], "authors": json.loads(row["authors"] or "[]"), "year": row["year"], "publisher": row["publisher"]}


def least_share(ours: dict, theirs: dict, letters: int) -> float:
    if catalogue.same_work(ours, theirs):
        return SAME_TEXT if catalogue.same_edition(ours, theirs) else WHOLE_TEXT
    return PART_TEXT if letters <= SHORT_LETTERS else WHOLE_TEXT


def is_twin(item: sqlite3.Row, row: sqlite3.Row, seen: dict, theirs: dict) -> bool:
    ours, known = work_of(item), work_of(row)
    if len(seen["passages"]) >= FEW_PASSAGES and theirs["letters"] >= FEW_LETTERS:
        return theirs["share"] >= least_share(ours, known, seen["letters"])
    is_named = bool(ours["authors"] and known["authors"]) and catalogue.same_work(ours, known)
    is_other = bool(ours["year"] and known["year"] and ours["year"] != known["year"] and ours["publisher"] and known["publisher"]) and not catalogue.same_house(ours["publisher"], known["publisher"])
    return is_named and not is_other and numbers(ours["title"]) == numbers(known["title"]) and near(seen["pages"], theirs["pages"])


def front_text(conn: sqlite3.Connection, row: sqlite3.Row) -> str:
    kept = conn.execute("SELECT status, text FROM front_texts WHERE item_id=? AND sha256=?", (row["id"], row["sha256"])).fetchone()
    if not kept:
        now = server.now_iso()
        conn.execute("INSERT INTO front_texts(item_id,sha256,available_at,created_at) VALUES(?,?,?,?)", (row["id"], row["sha256"], now, now))
        conn.commit()
    if not kept or kept["status"] == "queued":
        raise Unread
    return book_text.letters(kept["text"])


def is_worth_reading(item: sqlite3.Row, row: sqlite3.Row, seen: dict, theirs: dict) -> bool:
    ours, known = numbers(item["title"]), numbers(row["title"])
    if row["extension"] != "pdf" or ours and known and ours != known:
        return False
    return near(seen["pages"], theirs["pages"]) or catalogue.same_work(work_of(item), work_of(row))


def share_of_front(conn: sqlite3.Connection, reader: Reader, item: sqlite3.Row, row: sqlite3.Row, seen: dict, theirs: dict, path: Path) -> float | None:
    is_scan, is_theirs_scan = seen["file_letters"] < FEW_LETTERS, theirs["letters"] < FEW_LETTERS
    ours = book_text.letters(seen["read"]) or (front_text(conn, item) if is_scan and item["id"] else "")
    known = front_text(conn, row) if is_theirs_scan else ""
    if is_scan and is_theirs_scan:
        if min(len(ours), len(known)) < FRONT_LETTERS:
            return None
        short, long = sorted((ours, known), key=len)
        wanted = book_text.passages(short)
        return sum(passage in long for passage in wanted) / len(wanted)
    front, whole = (ours, path) if is_scan else (known, seen["path"])
    return reader.ask("share", whole, book_text.passages(front))["share"] if len(front) >= FRONT_LETTERS else None


def is_twin_scan(item: sqlite3.Row, row: sqlite3.Row, seen: dict, theirs: dict, share: float | None) -> tuple[bool, bool]:
    if share is None or share >= OTHER_TEXT and share < FRONT_TEXT:
        return is_twin(item, row, {**seen, "passages": []}, theirs), False
    is_complete = near(seen["pages"], theirs["pages"]) or seen["pages"] <= theirs["pages"]
    ours, known = work_of(item), work_of(row)
    is_revised = catalogue.same_work(ours, known) and not catalogue.same_edition(ours, known)
    return share >= (WHOLE_TEXT if is_revised else FRONT_TEXT) and is_complete, True


def with_words(seen: dict, text: str, path: Path) -> dict:
    read = book_text.letters(text)
    seen = {**seen, "file_letters": seen["letters"], "read": text, "path": path}
    return {**seen, "passages": book_text.passages(read), "letters": len(read)} if read else seen


def by_its_name(shown: str, user: sqlite3.Row) -> dict:
    return {"id": "", "sha256": "", "extension": "", "owner_id": user["id"], "title": first_title(shown), "subtitle": None, "authors": "[]", "year": None, "publisher": None, "isbn": None, "journal_name": None}


def already_there(conn: sqlite3.Connection, reader: Reader, item: sqlite3.Row, seen: dict, beat) -> tuple[sqlite3.Row, bool] | None:
    waits = False
    for row in candidates(conn, item, seen["pages"]):
        beat()
        path = Path(server._long_path(server.resolve_storage_path(row["storage_key"])))
        with contextlib.suppress(ValueError, OSError, subprocess.TimeoutExpired):
            theirs = reader.ask("share", path, seen["passages"])
            is_scan = min(seen["file_letters"], theirs["letters"]) < FEW_LETTERS
            try:
                if not is_scan or not is_worth_reading(item, row, seen, theirs):
                    is_double, by_text = is_twin(item, row, seen, theirs), theirs["share"] > 0
                else:
                    is_double, by_text = is_twin_scan(item, row, seen, theirs, share_of_front(conn, reader, item, row, seen, theirs, path))
            except Unread:
                waits = True
                continue
            if is_double:
                return row, by_text
    if waits:
        raise Unread
    return None


def has_notes(conn: sqlite3.Connection, item: sqlite3.Row) -> bool:
    stored = conn.execute("SELECT sha256 FROM item_files WHERE item_id=?", (item["id"],)).fetchone()
    return bool(reading_shelf.noted(conn, item, stored["sha256"]))


def take_back(conn: sqlite3.Connection, item_id: str) -> None:
    vault.let_go(server, conn, item_id)
    stored = conn.execute("SELECT storage_key, sha256 FROM item_files WHERE item_id=?", (item_id,)).fetchone()
    conn.execute("DELETE FROM items WHERE id=?", (item_id,))
    server.audit(conn, None, "item.delete", "item", item_id, {"permanent": True, "reason": "the library has this text"})
    conn.commit()
    original_pages.forget(conn, server.DATA_DIR, stored["sha256"])
    vault.discard(server, item_id, stored["storage_key"])


def whole_length(isbn: str | None) -> int | None:
    if not isbn:
        return None
    with contextlib.suppress(catalogue.Unreachable, ValueError):
        entry = catalogue.ask(f"{catalogue.open_library()}/isbn/{isbn}.json")
        count = entry.get("number_of_pages") if isinstance(entry, dict) else None
        return count if isinstance(count, int) and count > 0 else None
    return None


def mark_part(conn: sqlite3.Connection, item: sqlite3.Row, shown: str, pages: int, is_pdf: bool) -> None:
    words = json.loads(item["keywords"] or "[]")
    if plain_title.EXCERPT in words or item["kind"] != "book":
        return
    whole = whole_length(item["isbn"]) if is_pdf else None
    if not (whole and pages < PART_OF_BOOK * whole or PART.search(shown.replace("_", " ")) and pages <= SHORT_PAGES):
        return
    extra = {**json.loads(item["extra"] or "{}"), **({"pages_of_the_whole": whole} if whole else {})}
    conn.execute("UPDATE items SET keywords=?, extra=?, updated_at=? WHERE id=?", (json.dumps([plain_title.EXCERPT, *words], ensure_ascii=False), json.dumps(extra, ensure_ascii=False), server.now_iso(), item["id"]))
    conn.commit()


def notice(titles: list[str]) -> None:
    notices.tell("Not added from reMarkable", titles, f"It can be a private paper, a book that you have already, or a file that cannot be read. To add it, move it into a reMarkable folder named {CHOSEN}.")


class Scans:
    def __init__(self, other=None):
        self.other = other

    def step(self, conn: sqlite3.Connection, engine) -> bool:
        roots = folders()
        row = next_row(conn, "scan") if roots else None
        if not row or not traffic.may_begin(is_heavy=True, is_alone=row["attempts"] > 0):
            return bool(roots) and self.read_front(conn, engine) or bool(self.other and self.other.step(conn, engine))
        path = file_of(home_of(roots, row["id"]), row["id"])
        if path is None:
            settle(conn, row["id"], "gone")
            return True
        try:
            text = engine.read(path)
        except ocr_engine.Unavailable as exc:
            try_later(conn, row, str(exc), counted=False)
            return True
        except Exception as exc:
            sys.stderr.write(traceback.format_exc())
            engine.stop()
            try_later(conn, row, type(exc).__name__)
            return True
        conn.execute("UPDATE remarkable_documents SET status='waiting', text=?, attempts=0 WHERE id=?", (text or " ", row["id"]))
        conn.commit()
        return True


    def read_front(self, conn: sqlite3.Connection, engine) -> bool:
        row = conn.execute(
            "SELECT t.*, f.storage_key FROM front_texts t LEFT JOIN item_files f ON f.item_id=t.item_id AND f.sha256=t.sha256 "
            "WHERE t.status='queued' AND t.available_at<=? ORDER BY t.created_at LIMIT 1", (server.now_iso(),)).fetchone()
        if not row or not traffic.may_begin(is_heavy=True, is_alone=row["attempts"] > 0):
            return False
        status, text, attempts, wait = "failed", "", row["attempts"] + 1, 0.0
        if row["storage_key"]:
            try:
                status, text = "done", engine.read(Path(server._long_path(server.resolve_storage_path(row["storage_key"]))))
            except ocr_engine.Unavailable:
                status, attempts, wait = "queued", row["attempts"], RETRY_SECONDS
            except Exception:
                sys.stderr.write(traceback.format_exc())
                engine.stop()
                status, wait = ("queued", RETRY_SECONDS) if attempts < MAX_ATTEMPTS else ("failed", 0.0)
        conn.execute(
            "UPDATE front_texts SET status=?, text=?, attempts=?, available_at=? WHERE item_id=? AND sha256=?",
            (status, text, attempts, server.iso_after(seconds=wait), row["item_id"], row["sha256"]))
        conn.commit()
        return True


class Lane(Watched):
    def __init__(self, reader: Reader):
        super().__init__("remarkable-lane")
        self.reader = reader
        self.halt = threading.Event()
        self.looks_at = 0.0
        self.left_out: list[str] = []
        self.tells_at = 0.0

    def silent_for(self) -> float:
        return 0.0 if self.reader.child else super().silent_for()

    def leave_out(self, conn: sqlite3.Connection, row: sqlite3.Row, shown: str, reason: str) -> None:
        settle(conn, row["id"], "left_out", reason)
        self.name_later(shown)

    def name_later(self, shown: str) -> None:
        self.tells_at = self.tells_at if self.left_out else time.monotonic() + NOTICE_SECONDS
        self.left_out.append(shown)

    def tell(self) -> None:
        if self.left_out and time.monotonic() >= self.tells_at:
            notice(self.left_out)
            self.left_out = []

    @traffic.one_piece
    def step(self, conn: sqlite3.Connection, roots: list[Path]) -> bool:
        for status, work in (("added", self.finish), ("waiting", self.take)):
            if (row := next_row(conn, status)) and traffic.may_begin():
                root = home_of(roots, row["id"])
                try:
                    work(conn, root, row)
                except Gone:
                    settle(conn, row["id"], "gone")
                except Unread:
                    try_later(conn, row, "a scan in the library is read first", UNREAD_SECONDS, counted=False)
                except vault.Refused as exc:
                    try_later(conn, row, exc.reason, counted=exc.reason != "no_space")
                except Exception as exc:
                    conn.rollback()
                    sys.stderr.write(traceback.format_exc())
                    try_later(conn, row, f"{type(exc).__name__}: {exc}")
                if row["attempts"] + 1 >= MAX_ATTEMPTS and status_of(conn, row["id"]) == "left_out" and self.is_unnamed(shown := title_of(root, row["id"])):
                    self.name_later(shown)
                return True
        return False

    def is_unnamed(self, shown: str) -> bool:
        return shown not in self.left_out

    def source(self, root: Path, name: str) -> tuple[Path, dict]:
        said = described_one(root, name)
        path = file_of(root, name)
        if path is None or not is_live(said):
            raise Gone
        return path, said

    def take(self, conn: sqlite3.Connection, root: Path, row: sqlite3.Row) -> None:
        path, said = self.source(root, row["id"])
        age = time.time() - changed_at(path)
        if age >= UNFINISHED_SECONDS and not is_whole(path):
            self.leave_out(conn, row, title_of(root, row["id"]), "the file is not complete")
            return
        if age < STILL_SECONDS or not is_whole(path):
            try_later(conn, row, "the file is still arriving", STILL_SECONDS, counted=False)
            return
        user = conn.execute("SELECT * FROM users WHERE id=?", (beta.owner_id(conn),)).fetchone()
        if not user:
            try_later(conn, row, "the library has no owner yet", counted=False)
            return
        shown = title_of(root, row["id"])
        if not row["is_chosen"]:
            seen = self.reader.ask("read", path)
            if row["text"]:
                seen["front"] = row["text"].split(ocr_engine.PAGE_BREAK)
            verdict = published.judge(shown, seen, authors_in(conn))
            if verdict == published.SCAN and not row["text"]:
                conn.execute("UPDATE remarkable_documents SET status='scan', attempts=0 WHERE id=?", (row["id"],))
                conn.commit()
                return
            if verdict != published.PUBLISHED:
                if found := already_there(conn, self.reader, by_its_name(shown, user), with_words(seen, row["text"], path), self.beat):
                    settle(conn, row["id"], "double", "the library has this text", found[0]["id"])
                    return
                self.leave_out(conn, row, shown, "it can be a private paper" if verdict == published.PRIVATE_PAPER else "it does not show where it was published")
                return
        kept = add(conn, user, row["id"], said, path)
        settle(conn, row["id"], "added" if kept.fresh else "double", None if kept.fresh else "the same file", kept.item_id)

    def finish(self, conn: sqlite3.Connection, root: Path, row: sqlite3.Row) -> None:
        item = conn.execute("SELECT i.*, f.storage_key, f.extension, f.sha256 FROM items i JOIN item_files f ON f.item_id=i.id WHERE i.id=?", (row["item_id"],)).fetchone()
        if not item or item["deleted_at"]:
            settle(conn, row["id"], "taken", "the owner removed it")
            return
        if item["metadata_state"] not in SETTLED:
            conn.execute("UPDATE remarkable_documents SET available_at=? WHERE id=?", (server.iso_after(seconds=5), row["id"]))
            conn.commit()
            return
        path = Path(server._long_path(server.resolve_storage_path(item["storage_key"])))
        seen = with_words(self.reader.ask("read", path), row["text"], path)
        twin, by_text = already_there(conn, self.reader, item, seen, self.beat) or (None, False)
        if twin and (by_text or not row["is_chosen"]) and not has_notes(conn, item):
            if twin["owner_id"] != item["owner_id"]:
                vault.refer(server, conn, item["owner_id"], twin["id"])
            take_back(conn, item["id"])
            conn.execute("UPDATE remarkable_documents SET item_id=? WHERE id=?", (twin["id"], row["id"]))
            if by_text:
                settle(conn, row["id"], "double", "the library has this text")
            else:
                self.leave_out(conn, row, json.loads(item["extra"] or "{}").get("original_filename") or item["title"], "the library has a book with this title, author and length")
            return
        mark_part(conn, item, json.loads(item["extra"] or "{}").get("original_filename") or "", seen["pages"], seen["is_pdf"])
        settle(conn, row["id"], "taken")
        print("a book from reMarkable is in the library", flush=True)

    def interrupt(self) -> None:
        self.reader.interrupt()

    def run(self) -> None:
        conn = server.db()
        try:
            self.serve(conn)
        finally:
            self.reader.interrupt()
            conn.close()

    def serve(self, conn: sqlite3.Connection) -> None:
        while not self.halt.is_set():
            self.beat()
            roots = folders()
            try:
                self.tell()
                if roots and time.monotonic() >= self.looks_at:
                    self.looks_at = time.monotonic() + LOOK_SECONDS
                    look(conn, roots)
                if roots and self.step(conn, roots):
                    continue
            except Exception:
                sys.stderr.write(traceback.format_exc())
                conn.rollback()
            self.halt.wait(2)


def shown_name(said: dict) -> str:
    return str(said.get("visibleName") or "Untitled")[:MOST_NAME].encode("utf-8", "replace").decode("utf-8")


def status_of(conn: sqlite3.Connection, name: str) -> str:
    return conn.execute("SELECT status FROM remarkable_documents WHERE id=?", (name,)).fetchone()["status"]


def title_of(root: Path, name: str) -> str:
    return shown_name(described_one(root, name))


def described_one(root: Path, name: str) -> dict:
    try:
        said = json.loads((root / f"{name}.metadata").read_text(encoding="utf-8"))
    except UNUSABLE:
        return {}
    return said if isinstance(said, dict) else {}


def make_lane() -> Lane:
    return Lane(Reader(server.DATA_DIR))
