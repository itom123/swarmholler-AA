from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
from pathlib import Path
from typing import Any

import beyond
import deep_index
import precedent
import reading_shelf
import translator
import xray
from translator import LANGUAGES, KINDS, About, Piece, tidy

BOOK = re.compile(r"[0-9a-fA-F-]{8,64}")
ITEM = re.compile(r"[0-9a-f]{8}")
TONGUE = re.compile(r"[a-z]{2,3}(?:-[A-Z][a-z]{3})?")
MOST_BODY = 256 * 1024
MOST_CHOICE = 16 * 1024
MOST_PIECES, MOST_SENTENCES, LONGEST_SENTENCE, MOST_LETTERS = 160, 120, 6000, 40_000
MOST_KEPT, MOST_CARDS, MOST_PAIRS = 400, 24, 60
MANY_PIECES = 160
CHANGES = 3
LAYOUTS, FACES, INKS, MENTIONS = ("place", "both"), ("auto", "serif", "sans", "kai"), ("print", "blue", "green", "red"), ("first", "all")
FLAGS = ("on", "xray")
MESSAGES = {
    "limit": "Translation goes on tomorrow.", "busy": "Many pages wait for their translation. It goes on by itself.",
    "refused": "The translation does not answer at the moment.", "unavailable": "The translation does not answer at the moment.",
    "no_text": "This book has no text.",
}
XRAY_MESSAGES = MESSAGES | {"limit": "The X-ray goes on tomorrow."}


def changes() -> int:
    return int(os.environ.get("BABEL_TRANSLATION_CHANGES", str(CHANGES)))


def clean_book(said: Any, to: str | None) -> dict[str, Any] | None:
    if isinstance(said, bool):
        return {"on": said, **({"to": to, "used": [to]} if said and to else {})}
    if not isinstance(said, dict):
        return None
    book: dict[str, Any] = {name: said[name] for name in FLAGS if isinstance(said.get(name), bool)}
    used = said.get("used")
    if isinstance(used, list):
        book["used"] = list(dict.fromkeys(one for one in used if isinstance(one, str) and one in LANGUAGES))
        if said.get("to") in book["used"]:
            book["to"] = said["to"]
    return book


def clean_xray(said: dict[str, Any]) -> dict[str, Any]:
    clean: dict[str, Any] = {name: said[name] for name, values in {"mentions": MENTIONS, "ink": INKS}.items() if isinstance(said.get(name), str) and said[name] in values}
    clean |= {name: said[name] for name in ("on", "ahead") if isinstance(said.get(name), bool)}
    if isinstance(said.get("kinds"), list):
        clean["kinds"] = [kind for kind in xray.KINDS if kind in said["kinds"]]
    return clean


def clean_choice(said: Any) -> dict[str, Any] | None:
    if not isinstance(said, dict):
        return None
    allowed = {"layout": LAYOUTS, "face": FACES, "ink": INKS, "to": tuple(LANGUAGES)}
    choice: dict[str, Any] = {name: said[name] for name, values in allowed.items() if isinstance(said.get(name), str) and said[name] in values}
    choice |= {name: said[name] for name in ("heads", "notes", "captions") if isinstance(said.get(name), bool)}
    for name, (least, most) in {"size": (0.8, 1.3), "faint": (0.2, 1.0)}.items():
        if isinstance(said.get(name), (int, float)) and not isinstance(said[name], bool):
            choice[name] = round(min(most, max(least, float(said[name]))), 3)
    if isinstance(said.get("xray"), dict):
        choice["xray"] = clean_xray(said["xray"])
    if isinstance(said.get("pairs"), dict):
        choice["pairs"] = dict([(source, to) for source, to in said["pairs"].items() if TONGUE.fullmatch(source) and isinstance(to, str) and to in LANGUAGES][-MOST_PAIRS:])
    if isinstance(said.get("books"), dict):
        kept = [(name, book) for name, one in said["books"].items() if BOOK.fullmatch(name) and (book := clean_book(one, choice.get("to"))) is not None]
        choice["books"] = trimmed(dict(kept))
    return choice


def trimmed(books: dict[str, Any]) -> dict[str, Any]:
    more = len(books) - MOST_KEPT
    old = {name for name in [name for name, book in books.items() if not book.get("used")][:max(0, more)]}
    return {name: book for name, book in books.items() if name not in old}


def merged(before: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    books = dict(before.get("books", {}))
    for name, said in patch.get("books", {}).items():
        books[name] = books.pop(name, {}) | {flag: said[flag] for flag in FLAGS if flag in said}
    return before | patch | {"pairs": before.get("pairs", {}) | patch.get("pairs", {}), "xray": before.get("xray", {}) | patch.get("xray", {}), "books": trimmed(books)}


def with_xray(choice: dict[str, Any]) -> dict[str, Any]:
    is_on = choice.get("xray", {}).get("on", True)
    for book in choice.get("books", {}).values():
        if book.get("used"):
            book.setdefault("xray", is_on)
    return choice


def left(book: dict[str, Any]) -> int:
    return max(0, changes() - max(0, len(book.get("used", [])) - 1))


class Choices:
    lock = threading.Lock()

    def __init__(self, home: Path):
        self.home = home

    def _file(self, member: int) -> Path:
        return self.home / f"{int(member)}.json"

    def read(self, member: int) -> dict[str, Any]:
        with self.lock:
            return self._read(member)

    def _read(self, member: int) -> dict[str, Any]:
        try:
            return with_xray(clean_choice(json.loads(self._file(member).read_text(encoding="utf-8"))) or {})
        except (OSError, ValueError):
            return {}

    def _keep(self, member: int, choice: dict[str, Any]) -> dict[str, Any]:
        self.home.mkdir(parents=True, exist_ok=True)
        new = self._file(member).with_suffix(".new")
        new.write_text(json.dumps(choice, ensure_ascii=False), encoding="utf-8")
        os.replace(new, self._file(member))
        return choice

    def change(self, member: int, patch: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            return self._keep(member, merged(self._read(member), patch))

    def direct(self, member: int, name: str, to: str, source: str | None = None) -> dict[str, Any] | None:
        with self.lock:
            choice = self._read(member)
            books = choice.setdefault("books", {})
            book = books.pop(name, {})
            used = book.get("used", [])
            if to not in used and used and not left(book):
                return None
            books[name] = {**book, "to": to, "used": [*used, *([] if to in used else [to])]}
            choice["to"] = to
            if source:
                choice["pairs"] = {**choice.get("pairs", {}), source: to}
            return self._keep(member, with_xray(choice))["books"][name]


def about(conn: sqlite3.Connection, item_id: str) -> About:
    row = conn.execute("SELECT title, authors FROM items WHERE id=?", (item_id,)).fetchone()
    try:
        authors = json.loads(row["authors"] or "[]")
    except ValueError:
        authors = []
    return About(tidy(row["title"] or "")[:300], ", ".join(str(name) for name in authors[:3])[:200])


def pieces_of(said: Any) -> list[Piece] | None:
    if not isinstance(said, list) or not 0 < len(said) <= MOST_PIECES:
        return None
    found = []
    for one in said:
        kind, sentences = (one.get("kind"), one.get("text")) if isinstance(one, dict) else (None, None)
        if kind not in KINDS or not isinstance(sentences, list) or not 0 < len(sentences) <= MOST_SENTENCES:
            return None
        if any(not isinstance(text, str) or not 0 < len(text) <= LONGEST_SENTENCE for text in sentences):
            return None
        plain = tuple(tidy(text) for text in sentences)
        if not all(plain):
            return None
        found.append(Piece(kind, plain))
    return found if sum(len(piece.text) for piece in found) <= MOST_LETTERS else None


def share_of(said: Any) -> float | None:
    return min(1.0, max(0.0, float(said))) if isinstance(said, (int, float)) and not isinstance(said, bool) else None


def shown(choice: dict[str, Any]) -> dict[str, Any]:
    return choice | {"books": {name: book | {"left": left(book)} for name, book in choice.get("books", {}).items()}}


def followed(context, conn: sqlite3.Connection, user, item: sqlite3.Row, job: xray.Job, is_far: bool) -> dict[str, Any]:
    def count(titles: list[str], authors: list[str], forms: list[str]) -> list[precedent.Witness]:
        rows = beyond.find(context, conn, user, "precedent", {"titles": titles, "authors": authors, "forms": forms})
        return [precedent.Witness({key: value for key, value in row.items() if key not in ("counts", "parts")}, dict(zip(forms, row["counts"]))) for row in rows if len(row.get("counts") or []) == len(forms)]

    may_ask = beyond.is_published(item) and deep_index.budget(conn, user["id"])["enabled"]
    conn.rollback()
    if is_far and not may_ask:
        raise context.ApiError(403, "private_paper", "The words of a private paper stay here.")
    answer = context.XRAYS.follow(job, count) if is_far else context.XRAYS.standing(job)
    return {"state": "none"} if answer["state"] == "open" and not may_ask else answer


def handle(handler, conn: sqlite3.Connection, user, method: str, path: str, context) -> None:
    if handler.headers.get("X-Library-Account") != str(user["id"]):
        raise context.ApiError(403, "other_account", "This translation belongs to another account.")
    is_on = translator.is_on() and bool(context.setting(conn, "llm_enabled", True))
    choices = Choices(context.DATA_DIR / "translations" / "members")
    wrong = context.ApiError(400, "invalid_request", "This request is not valid.")
    if path == "/choice" and method == "GET":
        faces = context.FACES
        handler.send_json(200, {
            "enabled": is_on, "choice": shown(choices.read(user["id"])), "changes": changes(), "faces": {"address": faces.address, "ready": list(faces.ready)},
            "languages": [{"id": name, "name": english, "own": own} for name, (english, own) in LANGUAGES.items()]})
        return
    if path == "/choice" and method == "PUT":
        patch = clean_choice(handler.read_json(MOST_CHOICE))
        if patch is None:
            raise wrong
        if new := set(patch.get("books", {})) - set(choices.read(user["id"]).get("books", {})):
            patch["books"] = {name: book for name, book in patch["books"].items() if name not in new or reading_shelf.file_named(conn, user, name)}
        handler.send_json(200, {"choice": shown(choices.change(user["id"], patch))})
        return
    if method != "POST" or path not in ("/direction", "/text", "/xray", "/xray/more", "/precedent"):
        raise context.ApiError(404, "not_found", "Nothing here.")
    said = handler.read_json(MOST_BODY)
    book, to = said.get("book"), said.get("to")
    if not isinstance(book, str) or not BOOK.fullmatch(book) or not (isinstance(to, str) and to in LANGUAGES or to is None and path == "/xray"):
        raise wrong
    pieces = pieces_of(said.get("pieces")) if path == "/text" else None
    ids = said.get("ids") if path == "/xray/more" else None
    if path == "/text" and pieces is None or path == "/xray/more" and (not isinstance(ids, list) or not 0 < len(ids) <= MOST_CARDS or not all(isinstance(one, str) and ITEM.fullmatch(one) for one in ids)):
        raise wrong
    if not is_on:
        raise context.ApiError(503, "disabled", "The translation is switched off.")
    file = reading_shelf.file_named(conn, user, book)
    if not file:
        raise context.ApiError(404, "no_item", "This book is not in the library.")
    if path == "/direction":
        source = said.get("from")
        made = choices.direct(user["id"], book, to, source if isinstance(source, str) and TONGUE.fullmatch(source) else None)
        if made is None:
            raise context.ApiError(409, "no_changes_left", "This book has no language changes left.")
        handler.send_json(200, {"book": made | {"left": left(made)}})
        return
    own = choices.read(user["id"]).get("books", {}).get(book, {})
    if to and to not in own.get("used", []):
        raise context.ApiError(409, "no_direction", "Choose this language for the book first.")
    details, share = about(conn, file["item_id"]), share_of(said.get("at"))
    item = conn.execute("SELECT * FROM items WHERE id=?", (file["item_id"],)).fetchone()
    stored = xray.Stored(file["sha256"], Path(context._long_path(context.resolve_storage_path(file["storage_key"]))), (file["extension"] or "").lower().lstrip("."))
    conn.rollback()
    try:
        if path == "/xray":
            stage = said.get("stage") if said.get("stage") in xray.STAGES else xray.STAGES[0]
            answer = context.XRAYS.see(xray.Job(user["id"], stored, details, to, stage, share or 0.0), have=str(said.get("have") or "")[:16])
            handler.send_json(200, {**answer, "message": XRAY_MESSAGES.get(answer["trouble"] or "")})
            return
        if path == "/precedent":
            handler.send_json(200, followed(context, conn, user, item, xray.Job(user["id"], stored, details, to, "whole", 0.0), said.get("far") is True))
            return
        if path == "/xray/more":
            handler.send_json(200, {"more": context.XRAYS.more(user["id"], stored, to, ids)})
            return
        if share is not None:
            is_whole = own["xray"] or len(context.TRANSLATOR.book(file["sha256"], to).texts) > MANY_PIECES
            context.XRAYS.warm(xray.Job(user["id"], stored, details, to, xray.STAGES[is_whole], share))
        made = context.TRANSLATOR.ask(user["id"], file["sha256"], to, pieces, details, ahead=said.get("ahead") is True, fresh=said.get("fresh") is True, share=share, late=said.get("late") is True)
    except translator.Trouble as trouble:
        raise context.ApiError(503, trouble.code, MESSAGES.get(trouble.code, MESSAGES["unavailable"])) from None
    handler.send_json(200, {
        "texts": {str(at): text for at, text in made.texts.items()}, "waiting": made.waiting,
        "trouble": made.trouble, "message": MESSAGES.get(made.trouble or "")})
