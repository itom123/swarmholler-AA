from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
from pathlib import Path
from typing import Any

import reading_shelf
import translator
from translator import LANGUAGES, KINDS, About, Piece, tidy

BOOK = re.compile(r"[0-9a-fA-F-]{8,64}")
MOST_BODY = 256 * 1024
MOST_CHOICE = 16 * 1024
MOST_PIECES, MOST_SENTENCES, LONGEST_SENTENCE, MOST_LETTERS = 160, 120, 6000, 40_000
MOST_KEPT = 400
WORD = re.compile(r"[A-Za-z][\w-]{0,31}")
LAYOUTS, FACES, INKS = ("place", "both"), ("auto", "serif", "sans", "kai"), ("print", "blue", "green", "red")
MESSAGES = {
    "limit": "Translation goes on tomorrow.", "busy": "Many pages wait for their translation. It goes on by itself.",
    "refused": "The translation does not answer at the moment.", "unavailable": "The translation does not answer at the moment.",
}


def clean_choice(said: Any) -> dict[str, Any] | None:
    if not isinstance(said, dict):
        return None
    allowed = {"layout": LAYOUTS, "face": FACES, "ink": INKS, "to": tuple(LANGUAGES)}
    choice: dict[str, Any] = {name: said[name] for name, values in allowed.items() if isinstance(said.get(name), str) and said[name] in values}
    choice |= {name: said[name] for name in ("heads", "notes", "captions") if isinstance(said.get(name), bool)}
    for name, (least, most) in {"size": (0.8, 1.3), "faint": (0.2, 1.0)}.items():
        if isinstance(said.get(name), (int, float)) and not isinstance(said[name], bool):
            choice[name] = round(min(most, max(least, float(said[name]))), 3)
    if isinstance(said.get("always"), list):
        choice["always"] = list(dict.fromkeys(one for one in said["always"] if isinstance(one, str) and WORD.fullmatch(one)))[:40]
    if isinstance(said.get("books"), dict):
        kept = [(name, is_on) for name, is_on in said["books"].items() if BOOK.fullmatch(name) and isinstance(is_on, bool)]
        choice["books"] = dict(kept[-MOST_KEPT:])
    return choice


def merged(before: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    books = {name: is_on for name, is_on in before.get("books", {}).items() if name not in patch.get("books", {})} | patch.get("books", {})
    return before | patch | {"books": dict(list(books.items())[-MOST_KEPT:])}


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
            return clean_choice(json.loads(self._file(member).read_text(encoding="utf-8"))) or {}
        except (OSError, ValueError):
            return {}

    def change(self, member: int, patch: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self.home.mkdir(parents=True, exist_ok=True)
            choice = merged(self._read(member), patch)
            new = self._file(member).with_suffix(".new")
            new.write_text(json.dumps(choice, ensure_ascii=False), encoding="utf-8")
            os.replace(new, self._file(member))
            return choice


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


def handle(handler, conn: sqlite3.Connection, user, method: str, path: str, context) -> None:
    if handler.headers.get("X-Library-Account") != str(user["id"]):
        raise context.ApiError(403, "other_account", "This translation belongs to another account.")
    is_on = translator.is_on() and bool(context.setting(conn, "llm_enabled", True))
    choices = Choices(context.DATA_DIR / "translations" / "members")
    wrong = context.ApiError(400, "invalid_request", "This request is not valid.")
    if path == "/choice" and method == "GET":
        faces = context.FACES
        handler.send_json(200, {
            "enabled": is_on, "choice": choices.read(user["id"]), "faces": {"address": faces.address, "ready": list(faces.ready)},
            "languages": [{"id": name, "name": english, "own": own} for name, (english, own) in LANGUAGES.items()]})
        return
    if path == "/choice" and method == "PUT":
        patch = clean_choice(handler.read_json(MOST_CHOICE))
        if patch is None:
            raise wrong
        handler.send_json(200, {"choice": choices.change(user["id"], patch)})
        return
    if path != "/text" or method != "POST":
        raise context.ApiError(404, "not_found", "Nothing here.")
    said = handler.read_json(MOST_BODY)
    book, to, pieces = said.get("book"), said.get("to"), pieces_of(said.get("pieces"))
    if not isinstance(book, str) or not BOOK.fullmatch(book) or not isinstance(to, str) or to not in LANGUAGES or pieces is None:
        raise wrong
    if not is_on:
        raise context.ApiError(503, "disabled", "The translation is switched off.")
    file = reading_shelf.file_named(conn, user, book)
    if not file:
        raise context.ApiError(404, "no_item", "This book is not in the library.")
    details, sha256 = about(conn, file["item_id"]), file["sha256"]
    conn.rollback()
    try:
        answer = context.TRANSLATOR.ask(user["id"], sha256, to, pieces, details, ahead=said.get("ahead") is True, fresh=said.get("fresh") is True)
    except translator.Trouble as trouble:
        raise context.ApiError(503, trouble.code, MESSAGES.get(trouble.code, MESSAGES["unavailable"])) from None
    handler.send_json(200, {
        "texts": {str(at): text for at, text in answer.texts.items()}, "waiting": answer.waiting,
        "trouble": answer.trouble, "message": MESSAGES.get(answer.trouble or "")})
