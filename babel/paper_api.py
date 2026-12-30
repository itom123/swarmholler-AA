from __future__ import annotations

import base64
import contextlib
import hashlib
import logging
import re
import sqlite3
import traceback
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple

import beta
import paper_index
import paper_sheets
import paper_words
import reading_shelf
from paper_index import Page, Piece

LOG = logging.getLogger("paper")
FEATURE = "paper"
MOST_BODY = 8192
MOST_QUERY = 160
MOST_HITS, USUAL_HITS, FARTHEST = 50, 20, 10_000
REVISION = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
PICTURE = re.compile(REVISION.pattern + r"\.(?:png|jpe?g)")
PICTURE_TYPES = {b"\x89PNG\r\n\x1a\n": "image/png", b"\xff\xd8\xff": "image/jpeg"}
DIGEST = re.compile(r"[0-9a-f]{64}")
BOOK = re.compile(r"[0-9a-fA-F-]{8,64}")
MOST_LAYERS = 8
MOST_SMALL, MOST_WHOLE = 24, 2
SAME_FILE = (
    "SELECT min(i.id) AS item_id, min(f.page_count) AS pages FROM item_files f JOIN items i ON i.id=f.item_id "
    "WHERE f.sha256=? AND f.extension='pdf' AND i.deleted_at IS NULL AND i.owner_id=? GROUP BY f.sha256 HAVING count(*)=1"
)


class Share(NamedTuple):
    page: Page
    number: int


def owner_of(context, conn: sqlite3.Connection) -> sqlite3.Row | None:
    row = conn.execute("SELECT * FROM users WHERE id=?", (beta.owner_id(conn),)).fetchone()
    return row if row and row["status"] == "active" and context.library_access(conn, row) == "granted" else None


def is_shown(context, conn: sqlite3.Connection, user) -> bool:
    owner = owner_of(context, conn) if user and paper_index.path() else None
    return bool(owner) and (user["id"] == owner["id"] or conn.execute("SELECT 1 FROM paper_shares WHERE owner_id=?", (owner["id"],)).fetchone() is not None)


class Desk:
    def __init__(self, handler, conn: sqlite3.Connection, user, context):
        self.handler, self.conn, self.user, self.context = handler, conn, user, context
        self.owner = owner_of(context, conn)
        self._sizes: dict[str, dict] | None = None
        self.is_owner = self.owner is not None and self.owner["id"] == user["id"]
        self.ended: list[sqlite3.Row] = []

    def refuse(self, status: int, code: str, message: str) -> Exception:
        return self.context.ApiError(status, code, message)

    def nothing(self) -> Exception:
        return self.refuse(404, "not_found", "Nothing here.")

    def wrong(self) -> Exception:
        return self.refuse(400, "invalid_request", "This request is not valid.")

    def body(self, *known: str) -> dict[str, Any]:
        said = self.handler.read_json(MOST_BODY)
        if not said.keys() <= set(known):
            raise self.wrong()
        return said

    def number(self, said: dict[str, Any], name: str, usual: int, least: int, most: int) -> int:
        value = said.get(name, usual)
        if type(value) is not int or not least <= value <= most:
            raise self.wrong()
        return value

    def named(self, said: dict[str, Any], name: str, form: re.Pattern[str]) -> str:
        value = said.get(name)
        if not isinstance(value, str) or not form.fullmatch(value):
            raise self.wrong()
        return value

    @contextlib.contextmanager
    def notes(self) -> Iterator[paper_index.Index]:
        known = [row["id"] for row in self.conn.execute("SELECT id FROM remarkable_documents")]
        with paper_index.reading(self.owner["id"]) as index:
            if not index.has_one_of(known):
                raise paper_index.Unreadable("it belongs to another library")
            yield index

    def shares(self, index: paper_index.Index) -> dict[str, Share]:
        rows = self.conn.execute("SELECT * FROM paper_shares WHERE owner_id=? ORDER BY shared_at DESC, revision", (self.owner["id"],)).fetchall()
        pages = index.pages(row["revision"] for row in rows)
        live = {row["revision"]: Share(pages[row["revision"]], row["page"]) for row in rows if row["revision"] in pages and paper_index.digest_of(pages[row["revision"]]) == row["digest"]}
        self.ended = [row for row in rows if row["revision"] not in live]
        return live

    def tidy(self) -> None:
        try:
            for row in self.ended:
                if self.conn.execute("DELETE FROM paper_shares WHERE revision=? AND shared_at=?", (row["revision"], row["shared_at"])).rowcount:
                    self.context.audit(self.conn, None, "item.unpublish", FEATURE, row["revision"])
            self.conn.commit()
        except sqlite3.OperationalError:
            self.conn.rollback()

    def links(self, pages: list[Page]) -> dict[str, str]:
        placed = [page for page in pages if page.format == "pdf" and page.source_page]
        sums = paper_index.checksums(self.owner["id"], (page.document for page in placed))
        files = {sha256: self.conn.execute(SAME_FILE, (sha256, self.owner["id"])).fetchone() for sha256 in set(sums.values())}
        found = {}
        for page in placed:
            file = files.get(sums.get(page.document))
            if file and page.source_page <= (file["pages"] or page.source_page):
                found[page.revision] = file["item_id"]
        return found

    @property
    def sizes(self) -> dict[str, dict]:
        if self._sizes is None:
            self._sizes = paper_index.sizes(self.owner["id"]) if self.is_owner else {}
        return self._sizes

    def notebooks(self) -> dict[str, Any]:
        self.body()
        if not (self.is_owner and paper_index.path()):
            return {"notebooks": []}
        with self.notes() as index:
            sheets = index.sheets()
        found: dict[str, dict[str, Any]] = {}
        for sheet in sheets:
            if sheet.revision in self.sizes:
                book = found.setdefault(sheet.document, {
                    "id": sheet.document, "title": sheet.title, "format": sheet.format, "pages": 0,
                    "changedAt": sheet.modified_ms, "first": {"revision": sheet.revision, "number": sheet.number, **self.sizes[sheet.revision]}})
                book["pages"] += 1
        return {"notebooks": list(found.values())}

    def notebook(self) -> dict[str, Any]:
        name = self.named(self.body("id"), "id", REVISION)
        self.need_index()
        if not self.is_owner:
            raise self.nothing()
        with self.notes() as index:
            sheets = [sheet for sheet in index.sheets(name) if sheet.revision in self.sizes]
        if not sheets:
            raise self.nothing()
        first = sheets[0]
        return {
            "id": name, "title": first.title, "format": first.format,
            "pages": [{"revision": sheet.revision, "number": sheet.number, **self.sizes[sheet.revision]} for sheet in sheets]}

    def sheets(self) -> dict[str, Any]:
        said = self.body("revisions", "whole")
        wanted, is_whole = said.get("revisions"), said.get("whole", False)
        if not isinstance(is_whole, bool) or not isinstance(wanted, list) or not 0 < len(wanted) <= (MOST_WHOLE if is_whole else MOST_SMALL):
            raise self.wrong()
        if any(not isinstance(one, str) or not REVISION.fullmatch(one) for one in wanted):
            raise self.wrong()
        self.need_index()
        if not self.is_owner:
            raise self.nothing()
        with self.notes() as index:
            here = {sheet.revision for sheet in index.sheets()}
        return {"sheets": paper_index.drawings(self.owner["id"], here.intersection(wanted), is_whole)}

    def picture(self) -> dict[str, Any]:
        said = self.body("revision", "name")
        revision, name = self.named(said, "revision", REVISION), self.named(said, "name", PICTURE)
        self.need_index()
        if not self.is_owner:
            raise self.nothing()
        with self.notes() as index:
            is_here = any(sheet.revision == revision for sheet in index.sheets())
        data = paper_index.picture(self.owner["id"], revision, name) if is_here else None
        kind = next((kind for head, kind in PICTURE_TYPES.items() if data and data.startswith(head)), None)
        if kind is None:
            raise self.nothing()
        return {"type": kind, "data": base64.b64encode(data).decode("ascii")}

    def hit(self, page: Page, piece: Piece, number: int, is_shared: bool, wanted: list[str], item_id: str | None = None) -> dict[str, Any]:
        name = self.owner["display_name"] if not self.is_owner and self.owner["show_on_public_items"] else None
        return {
            "id": piece.note, "revision": page.revision, "kind": piece.kind, "origin": piece.origin, "title": page.title, "page": number, "sourcePage": page.source_page,
            "text": piece.text, "snippet": paper_words.snippet(piece.text, wanted), "owner": self.is_owner, "ownerName": name, "shared": is_shared, "format": page.format, "itemId": item_id,
            "notebook": page.document if page.revision in self.sizes else None,
        }

    def own_hits(self, pages: dict[str, Page], shares: dict[str, Share], wanted: list[str], chosen: list[tuple[str, str]]) -> list[dict[str, Any]]:
        links = self.links([pages[revision] for revision in {revision: None for revision, _ in chosen}])
        pieces = {(page.revision, piece.note): piece for page in pages.values() for piece in page.pieces}
        found = [(pages[revision], pieces[revision, note]) for revision, note in chosen]
        return [self.hit(page, piece, page.number, page.revision in shares and paper_index.is_confirmed(piece), wanted, links.get(page.revision)) for page, piece in found]

    def received_hits(self, shares: list[Share], wanted: list[str]) -> list[dict[str, Any]]:
        return [
            self.hit(share.page, piece, share.number, True, wanted)
            for share in shares for piece in paper_index.confirmed(share.page) if paper_words.holds(paper_words.runs(piece.text), wanted)]

    def search(self) -> dict[str, Any]:
        said = self.body("q", "offset", "limit")
        query, offset, limit = said.get("q"), self.number(said, "offset", 0, 0, FARTHEST), self.number(said, "limit", USUAL_HITS, 1, MOST_HITS)
        if not isinstance(query, str) or not 0 < len(query.strip()) <= MOST_QUERY:
            raise self.wrong()
        answer = {"enabled": paper_index.path() is not None, "total": 0, "hits": [], "possibleInk": []}
        wanted = paper_words.terms(query)
        if not answer["enabled"] or not self.owner or not wanted:
            return answer
        with self.notes() as index:
            shares = self.shares(index)
            if not self.is_owner:
                hits = self.received_hits(list(shares.values()), wanted)
                return {**answer, "total": len(hits), "hits": hits[offset:offset + limit]}
            total, chosen = index.search(wanted, limit, offset)
            pages, leads = index.pages(revision for revision, _ in chosen), [] if offset else index.leads(query)
        return {
            **answer, "total": total, "hits": self.own_hits(pages, shares, wanted, chosen),
            "possibleInk": [{"revision": lead.revision, "title": lead.title, "page": lead.number, "format": lead.format, "notebook": lead.document if lead.revision in self.sizes else None} for lead in leads],
        }

    def page(self) -> dict[str, Any]:
        revision = self.named(self.body("revision"), "revision", REVISION)
        self.need_index()
        if not self.owner:
            raise self.nothing()
        with self.notes() as index:
            shares = self.shares(index)
            page = index.pages([revision]).get(revision) if self.is_owner else None
        share = shares.get(revision)
        if not self.is_owner and share:
            return {"revision": revision, "hits": self.received_hits([share], []), "shared": True, "owner": False, "digest": None, "unread": 0}
        if page is None:
            raise self.nothing()
        hits = self.own_hits({revision: page}, shares, [], [(revision, piece.note) for piece in paper_index.confirmed(page)])
        return {"revision": revision, "hits": hits, "shared": share is not None, "owner": True, "digest": paper_index.digest_of(page), "unread": page.unread}

    def layer(self) -> dict[str, Any]:
        said = self.body("book", "pages", "q")
        name, wanted, query = self.named(said, "book", BOOK), said.get("pages"), said.get("q")
        if wanted is not None and (not isinstance(wanted, list) or not 0 < len(wanted) <= MOST_LAYERS or any(type(page) is not int for page in wanted)):
            raise self.wrong()
        if query is not None and (wanted is not None or not isinstance(query, str) or not 0 < len(query.strip()) <= MOST_QUERY):
            raise self.wrong()
        if wanted is None and query is None and not (self.is_owner and paper_index.path()):
            return {"enabled": False, "pages": {}}
        self.need_index()
        file = reading_shelf.file_named(self.conn, self.user, name) if self.is_owner else None
        if not file:
            raise self.nothing()
        with self.notes() as index:
            placed = self.placed(index, file)
            if query is not None:
                return {"found": self.found_in(index, placed, query)}
        chosen = [revision for revision, spots in placed.items() if wanted is None or any(page in wanted for page, _ in spots)]
        layers = paper_index.layers(self.owner["id"], chosen, wanted is not None)
        if wanted is None:
            drawn = defaultdict(list)
            for revision in layers:
                for page, _ in placed[revision]:
                    drawn[page].append(revision)
            return {"enabled": True, "pages": {page: hashlib.sha256(" ".join(sorted(revisions)).encode()).hexdigest()[:12] for page, revisions in sorted(drawn.items())}}
        return {"layers": [
            {"page": page, **({"sheet": box} if box else {}), **layers[revision]}
            for revision in chosen if revision in layers for page, box in placed[revision] if page in wanted]}

    def placed(self, index: paper_index.Index, file: sqlite3.Row) -> dict[str, list[tuple[int, tuple | None]]]:
        owner = self.owner["id"]
        if file["extension"] != "pdf":
            return {revision: [(page, None)] for revision, page in index.placed(paper_index.tablet_files(owner).get(file["sha256"], [])).items()}
        found = {revision: [(page, None)] for revision, page in index.placed(paper_index.documents_with(owner, file["sha256"])).items()}
        for before, (pages, sheets) in paper_sheets.earlier(self.conn, self.context.DATA_DIR, file["sha256"], self.context.resolve_storage_path(file["storage_key"])).items():
            for revision, page in index.placed(paper_index.documents_with(owner, before)).items():
                if page in pages and not sheets[page - 1].rotation:
                    found[revision] = [(now, sheets[page - 1].box) for now in pages[page]]
        return found

    def found_in(self, index: paper_index.Index, placed: dict[str, list[tuple[int, tuple | None]]], query: str) -> list[dict[str, Any]]:
        wanted = paper_words.terms(query)
        if not wanted:
            return []
        found = [
            {"page": placed[page.revision][0][0], "text": paper_words.snippet(piece.text, wanted)}
            for page in index.pages(placed).values() for piece in page.pieces if paper_words.holds(paper_words.runs(piece.text), wanted)]
        found += [{"page": placed[lead.revision][0][0], "text": None} for lead in index.leads(query, FARTHEST) if lead.revision in placed]
        return sorted(found, key=lambda one: (one["page"], one["text"] is None, one["text"] or ""))[:FARTHEST]

    def share(self) -> dict[str, Any]:
        if not self.is_owner:
            raise self.nothing()
        said = self.body("revision", "shared", "digest")
        revision, is_shared = self.named(said, "revision", REVISION), said.get("shared")
        if not isinstance(is_shared, bool):
            raise self.wrong()
        if is_shared:
            self.publish(revision, self.named(said, "digest", DIGEST))
        elif self.conn.execute("DELETE FROM paper_shares WHERE revision=? AND owner_id=?", (revision, self.owner["id"])).rowcount:
            self.context.audit(self.conn, self.user["id"], "item.unpublish", FEATURE, revision)
        self.conn.commit()
        return {"revision": revision, "shared": is_shared}

    def publish(self, revision: str, digest: str) -> None:
        self.need_index()
        with self.notes() as index:
            page = index.pages([revision]).get(revision)
        if page is None or paper_index.digest_of(page) != digest:
            raise self.refuse(409, "changed", "This page is different now. Read it again before you share it.")
        self.conn.execute(
            "INSERT INTO paper_shares(revision,owner_id,digest,page,shared_at) VALUES(?,?,?,?,?) "
            "ON CONFLICT(revision) DO UPDATE SET owner_id=excluded.owner_id, digest=excluded.digest, page=excluded.page, shared_at=excluded.shared_at",
            (revision, self.owner["id"], digest, page.number, self.context.now_iso()))
        self.context.audit(self.conn, self.user["id"], "item.publish", FEATURE, revision)

    def need_index(self) -> None:
        if paper_index.path() is None:
            raise self.refuse(503, "disabled", "The notes are switched off.")

    def answer(self, method: str, path: str) -> dict[str, Any]:
        work = {"/search": self.search, "/page": self.page, "/share": self.share, "/layer": self.layer, "/notebooks": self.notebooks, "/notebook": self.notebook, "/sheets": self.sheets, "/picture": self.picture}.get(path)
        if work is None or method != "POST":
            raise self.nothing()
        try:
            return work()
        except BaseException:
            self.conn.rollback()
            raise
        finally:
            self.tidy()


def handle(handler, conn: sqlite3.Connection, user, method: str, path: str, context) -> None:
    if handler.headers.get("X-Library-Account") != str(user["id"]):
        raise context.ApiError(403, "other_account", "These notes belong to another account.")
    try:
        answer = Desk(handler, conn, user, context).answer(method, path)
    except (context.ApiError, ConnectionError):
        raise
    except paper_index.Unreadable as trouble:
        LOG.warning("the index cannot be read: %s", trouble)
        raise context.ApiError(503, "unavailable", "The notes cannot be read at the moment.") from None
    except Exception as trouble:
        place = traceback.extract_tb(trouble.__traceback__)[-1]
        LOG.error("%s in %s, line %s", type(trouble).__name__, Path(place.filename).name, place.lineno)
        raise context.ApiError(500, "internal_error", "Something went wrong. Please try again.") from None
    handler.send_json(200, answer)
