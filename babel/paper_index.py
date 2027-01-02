from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sqlite3
import time
import zlib
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path
from typing import NamedTuple

import paper_words

SETTING = "BABEL_PAPER_INDEX"
NOTES, LEDGER, LAYERS = (0x42504E31, 1), (0x42504931, 1), (0x42504C31, 1)
LEDGER_NAME, LAYERS_NAME = "identity.sqlite3", "layers.sqlite3"
MOST_LAYER = 32 * 1024 * 1024
MOST_PICTURE = 24 * 1024 * 1024
WAIT_SECONDS = 5
MOST_LEADS = 50
SAMPLE = 200
FORMATS = ("pdf", "epub")
ON_TABLET = "JOIN pages g ON g.key = r.page AND g.revision = r.key AND g.number IS NOT NULL JOIN documents d ON d.key = g.document AND d.owner = :owner AND d.state = 'present'"
IN_ORDER = "p.kind = 'ink', p.kind = 'highlight', p.position, p.key"
OF_THE_WORDS = f"JOIN passages p ON p.key = found.key AND p.is_current JOIN revisions r ON r.key = p.revision {ON_TABLET}"
COUNT = f"WITH found AS (SELECT rowid AS key FROM search WHERE search MATCH :words) SELECT count(*) FROM found {OF_THE_WORDS}"
SEARCH = (
    "WITH found AS MATERIALIZED (SELECT rowid AS key, bm25(search) AS place FROM search WHERE search MATCH :words) "
    f"SELECT r.id AS revision, p.note, min(found.place) OVER (PARTITION BY r.key) AS best FROM found {OF_THE_WORDS} "
    f"ORDER BY best, d.modified_ms DESC, r.key, {IN_ORDER} LIMIT :limit OFFSET :offset"
)
PAGES = (
    "SELECT r.key, r.id AS revision, d.id AS document, d.title, d.kind, g.number, g.source_page, g.newest = r.key AND r.state = 'read' AS is_certain, "
    "r.ink IS NOT NULL AND NOT EXISTS (SELECT 1 FROM transcripts t WHERE t.ink = r.ink AND t.method = 'person') AS unread "
    f"FROM revisions r {ON_TABLET} WHERE r.id IN (SELECT value FROM json_each(:revisions))"
)
PIECES = (
    "SELECT p.revision, p.note, p.kind, p.text, t.method FROM passages p JOIN revisions r ON r.key = p.revision "
    "LEFT JOIN inks i ON i.key = r.ink AND i.owner = :owner LEFT JOIN transcripts t ON t.key = p.transcript AND t.ink = i.key "
    f"WHERE p.is_current AND p.revision IN (SELECT value FROM json_each(:keys)) ORDER BY p.revision, {IN_ORDER}"
)
PLACED = (
    f"SELECT r.id AS revision, CASE d.kind WHEN 'epub' THEN g.number ELSE g.source_page END AS page FROM revisions r {ON_TABLET} "
    "WHERE (d.kind = 'epub' OR d.kind = 'pdf' AND g.source_page IS NOT NULL) AND d.id IN (SELECT value FROM json_each(:documents)) ORDER BY page, d.modified_ms, g.number"
)
FREE = "(d.kind NOT IN ('pdf', 'epub') OR d.kind = 'pdf' AND g.source_page IS NULL)"
SHEETS = (
    f"SELECT r.id AS revision, d.id AS document, d.title, d.kind, d.modified_ms, g.number FROM revisions r {ON_TABLET} WHERE {FREE} "
    "AND (:document IS NULL OR d.id = :document) ORDER BY d.modified_ms DESC, d.id, g.number"
)
WRITTEN_ON = (
    "SELECT 1 FROM pages g JOIN documents d ON d.key = g.document AND d.owner = :owner AND d.state = 'present' "
    "WHERE g.number IS NOT NULL AND g.newest IS NOT NULL AND d.id IN (SELECT value FROM json_each(:documents)) LIMIT 1"
)
LEADS = (
    "SELECT r.id AS revision, d.id AS document, d.title, g.number, d.kind FROM ink_candidates c JOIN inks i ON i.key = c.ink AND i.owner = :owner "
    f"JOIN revisions r ON r.ink = i.key AND r.state = 'read' {ON_TABLET} AND g.newest = r.key WHERE c.status = 'candidate' "
    "AND NOT EXISTS (SELECT 1 FROM json_each(:parts) WHERE instr(c.folded, value) = 0) AND NOT EXISTS (SELECT 1 FROM transcripts t WHERE t.ink = i.key) "
    "GROUP BY g.key ORDER BY d.modified_ms DESC, g.key LIMIT :limit"
)
WIDE_INK = (
    "SELECT d.id AS document, d.title, g.number, c.text FROM ink_candidates c JOIN inks i ON i.key = c.ink AND i.owner = :owner "
    f"JOIN revisions r ON r.ink = i.key AND r.state = 'read' {ON_TABLET} AND g.newest = r.key WHERE c.status = 'candidate' AND c.language IN ('zh-Hans', 'ja', 'ko') "
    "ORDER BY d.modified_ms DESC, d.id, g.number, c.language"
)


_place: Path | None = None


class Unreadable(Exception):
    pass


class Piece(NamedTuple):
    note: str
    kind: str
    origin: str | None
    text: str


class Page(NamedTuple):
    revision: str
    document: str
    title: str
    number: int
    source_page: int | None
    format: str
    pieces: tuple[Piece, ...]
    unread: int
    is_certain: bool


class Lead(NamedTuple):
    revision: str
    title: str
    number: int
    format: str
    document: str


class Sheet(NamedTuple):
    revision: str
    document: str
    title: str
    format: str
    modified_ms: int
    number: int


def is_confirmed(piece: Piece) -> bool:
    return piece.origin != "machine"


def confirmed(page: Page) -> list[Piece]:
    return [piece for piece in page.pieces if is_confirmed(piece)]


def digest_of(page: Page) -> str | None:
    pieces = confirmed(page)
    if not page.is_certain or not pieces:
        return None
    said = [page.revision, page.title, page.format, page.source_page, [[piece.kind, piece.text] for piece in pieces]]
    return hashlib.sha256(json.dumps(said).encode("ascii")).hexdigest()


def start() -> None:
    global _place
    chosen = os.environ.get(SETTING, "").strip()
    _place = Path(chosen) if chosen and chosen != "0" else None


def path() -> Path | None:
    return _place


def format_of(kind: str) -> str:
    return kind if kind in FORMATS else "notebook"


@contextlib.contextmanager
def _opened(place: Path, mark: tuple[int, int]) -> Iterator[sqlite3.Connection]:
    try:
        with contextlib.closing(sqlite3.connect(f"{place.as_uri()}?mode=ro", uri=True, isolation_level=None, timeout=WAIT_SECONDS)) as conn:
            conn.row_factory = sqlite3.Row
            conn.text_factory = lambda data: data.decode("utf-8", "replace")
            conn.execute("PRAGMA query_only=ON")
            conn.execute("PRAGMA trusted_schema=OFF")
            conn.execute("BEGIN")
            if tuple(conn.execute(f"PRAGMA {name}").fetchone()[0] for name in ("application_id", "user_version")) != mark:
                raise Unreadable("another kind of file")
            yield conn
    except (sqlite3.Error, ValueError) as trouble:
        raise Unreadable(type(trouble).__name__) from None


class Index:
    def __init__(self, conn: sqlite3.Connection, owner: str):
        self.conn, self.owner = conn, owner

    def rows(self, query: str, **values) -> list[sqlite3.Row]:
        return self.conn.execute(query, {"owner": self.owner, **values}).fetchall()

    def has_one_of(self, documents: Iterable[str]) -> bool:
        return bool(self.rows("SELECT 1 FROM documents WHERE owner = :owner AND id IN (SELECT value FROM json_each(:documents)) LIMIT 1", documents=json.dumps(list(documents))))

    def search(self, wanted: Sequence[str], limit: int, offset: int) -> tuple[int, list[tuple[str, str]]]:
        words = paper_words.match(wanted)
        total = self.rows(COUNT, words=words)[0][0]
        return total, [(row["revision"], row["note"]) for row in self.rows(SEARCH, words=words, limit=limit, offset=offset)]

    def pages(self, revisions: Iterable[str]) -> dict[str, Page]:
        rows = self.rows(PAGES, revisions=json.dumps(sorted(set(revisions))))
        pieces: dict[int, list[Piece]] = {row["key"]: [] for row in rows}
        for row in self.rows(PIECES, keys=json.dumps(list(pieces))):
            origin = ("person" if row["method"] == "person" else "machine") if row["kind"] == "ink" else None
            pieces[row["revision"]].append(Piece(row["note"], row["kind"], origin, row["text"]))
        return {
            row["revision"]: Page(
                row["revision"], row["document"], row["title"], row["number"], row["source_page"] if row["kind"] == "pdf" else None,
                format_of(row["kind"]), tuple(pieces[row["key"]]), row["unread"], bool(row["is_certain"]))
            for row in rows}

    def placed(self, documents: Iterable[str]) -> dict[str, int]:
        return {row["revision"]: row["page"] for row in self.rows(PLACED, documents=json.dumps(sorted(documents)))}

    def has_pages(self, documents: Iterable[str]) -> bool:
        return bool(self.rows(WRITTEN_ON, documents=json.dumps(sorted(documents))))

    def sheets(self, document: str | None = None) -> list[Sheet]:
        return [
            Sheet(row["revision"], row["document"], row["title"], format_of(row["kind"]), row["modified_ms"], row["number"])
            for row in self.rows(SHEETS, document=document)]

    def has_candidates(self) -> bool:
        return bool(self.rows("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'ink_candidates' AND :owner IS NOT NULL"))

    def wide_ink(self) -> list[sqlite3.Row]:
        return self.rows(WIDE_INK) if self.has_candidates() else []

    def leads(self, query: str, limit: int = MOST_LEADS) -> list[Lead]:
        parts = paper_words.folded(query).split()
        if not parts or not self.has_candidates():
            return []
        return [Lead(row["revision"], row["title"], row["number"], format_of(row["kind"]), row["document"]) for row in self.rows(LEADS, parts=json.dumps(parts), limit=limit)]


@contextlib.contextmanager
def reading(owner: int | str) -> Iterator[Index]:
    place = path()
    if place is None:
        raise Unreadable("no index")
    with _opened(place, NOTES) as conn:
        folding = conn.execute("SELECT value FROM facts WHERE name = 'folding'").fetchone()
        if not folding or folding[0] != paper_words.FOLDING:
            raise Unreadable("other search words")
        yield Index(conn, str(owner))


def checksums(owner: int | str, documents: Iterable[str]) -> dict[str, str]:
    place, asked = path(), sorted(set(documents))
    if place is None or not asked:
        return {}
    with contextlib.suppress(Unreadable), _opened(place.with_name(LEDGER_NAME), LEDGER) as conn:
        found = conn.execute(
            "SELECT document, sha256 FROM pdfs WHERE owner = ? AND document IN (SELECT value FROM json_each(?))", (str(owner), json.dumps(asked))).fetchall()
        return {row["document"]: row["sha256"] for row in found}
    return {}


def documents_with(owner: int | str, sha256: str) -> list[str]:
    place = path()
    if place is None:
        return []
    with contextlib.suppress(Unreadable), _opened(place.with_name(LEDGER_NAME), LEDGER) as conn:
        return [row["document"] for row in conn.execute("SELECT document FROM pdfs WHERE owner = ? AND sha256 = ? ORDER BY document", (str(owner), sha256))]
    return []


def tablet_files(owner: int | str) -> dict[str, list[str]]:
    place, found = path(), {}
    if place is None:
        return found
    with contextlib.suppress(Unreadable), _opened(place.with_name(LEDGER_NAME), LEDGER) as conn:
        for row in conn.execute(
                "SELECT k.sha256, k.document FROM latest l JOIN known_files k USING (document, kind, size, changed_ns) JOIN facts f ON f.name = 'account' "
                "WHERE k.is_whole = 1 AND f.value = ? ORDER BY k.sha256, k.document", (str(owner),)):
            found.setdefault(row["sha256"], []).append(row["document"])
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'listed'").fetchone():
            for row in conn.execute("SELECT t.sha256, t.document FROM listed t JOIN facts f ON f.name = 'account' WHERE f.value = ? ORDER BY t.sha256, t.document", (str(owner),)):
                if row["document"] not in found.get(row["sha256"], []):
                    found.setdefault(row["sha256"], []).append(row["document"])
    return found


def _from_the_ledger(query: str, *values: str) -> set[str]:
    place = path()
    if place is None:
        raise Unreadable("no index")
    with _opened(place.with_name(LEDGER_NAME), LEDGER) as conn:
        tables = {row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        return {row[0] for table in ("originals", "listed") if table in tables for row in conn.execute(query.format(table), values)}


def files_ever() -> set[str]:
    return _from_the_ledger("SELECT sha256 FROM {}")


def documents_ever(files: Iterable[str]) -> set[str]:
    return _from_the_ledger("SELECT document FROM {} WHERE sha256 IN (SELECT value FROM json_each(?))", json.dumps(sorted(files)))


def sizes(owner: int | str) -> dict[str, dict]:
    place, found = path(), {}
    if place is None:
        return found
    with contextlib.suppress(Unreadable), _opened(place.with_name(LAYERS_NAME), LAYERS) as conn:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sheets'").fetchone():
            for row in conn.execute("SELECT revision, template, left, top, wide, high, screen FROM sheets WHERE owner = ?", (str(owner),)):
                found[row["revision"]] = {name: row[name] for name in ("template", "left", "top", "wide", "high", "screen")}
    return found


def drawings(owner: int | str, revisions: Iterable[str], is_whole: bool) -> dict[str, dict]:
    place, found = path(), {}
    if place is None:
        return found
    query = "SELECT s.revision, l.data FROM sheets s JOIN layers l ON l.revision = s.revision AND l.format = 4" if is_whole else "SELECT s.revision, s.small AS data FROM sheets s"
    with contextlib.suppress(Unreadable), _opened(place.with_name(LAYERS_NAME), LAYERS) as conn:
        for row in conn.execute(f"{query} WHERE s.owner = ? AND s.revision IN (SELECT value FROM json_each(?))", (str(owner), json.dumps(sorted(set(revisions))))):
            found[row["revision"]] = json.loads(zlib.decompressobj().decompress(row["data"], MOST_LAYER))
    return found


def picture(owner: int | str, revision: str, name: str) -> bytes | None:
    place = path()
    if place is None:
        return None
    with contextlib.suppress(Unreadable), _opened(place.with_name(LAYERS_NAME), LAYERS) as conn:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'pictures'").fetchone():
            row = conn.execute("SELECT data FROM pictures WHERE owner = ? AND revision = ? AND name = ? AND length(data) <= ?", (str(owner), revision, name, MOST_PICTURE)).fetchone()
            return row and row["data"]
    return None


def layers(owner: int | str, revisions: Iterable[str], with_data: bool = True) -> dict[str, dict]:
    place, found = path(), {}
    if place is None:
        return found
    with contextlib.suppress(Unreadable), _opened(place.with_name(LAYERS_NAME), LAYERS) as conn:
        for row in conn.execute(
                f"SELECT revision, {'data' if with_data else 'NULL AS data'} FROM layers WHERE owner = ? AND format IN (1, 2, 3) AND revision IN (SELECT value FROM json_each(?))",
                (str(owner), json.dumps(sorted(set(revisions))))):
            found[row["revision"]] = json.loads(zlib.decompressobj().decompress(row["data"], MOST_LAYER)) if with_data else {}
    return found


def survey() -> list[dict]:
    with reading("") as index:
        owners = [row[0] for row in index.rows("SELECT DISTINCT owner FROM documents WHERE owner <> :owner ORDER BY owner")]
    return [survey_of(owner) for owner in owners]


def survey_of(owner: str) -> dict:
    began = time.monotonic()
    with reading(owner) as index:
        pages = index.pages(row[0] for row in index.rows(f"SELECT r.id FROM revisions r {ON_TABLET}"))
        pieces = [piece for page in pages.values() for piece in page.pieces]
        said = [paper_words.runs(piece.text) for piece in pieces]
        asked = [wanted for piece in pieces[::max(1, len(pieces) // SAMPLE)] if (wanted := paper_words.terms(piece.text[:SAMPLE])[:2])]
        agreed = sum(index.search(wanted, 1, 0)[0] == sum(paper_words.holds(one, wanted) for one in said) for wanted in asked)
        kinds = Counter(f"{piece.kind} {piece.origin or ''}".strip() for piece in pieces)
    documents = {page.document for page in pages.values() if page.format == "pdf"}
    return {
        "owner": owner, "pages": len(pages), "can_be_shared": sum(digest_of(page) is not None for page in pages.values()), "unread_ink": sum(page.unread for page in pages.values()),
        "pieces": dict(kinds), "searches": len(asked), "searches_that_agree": agreed, "pdfs": len(documents), "pdfs_with_a_checksum": len(checksums(owner, documents)),
        "milliseconds": round((time.monotonic() - began) * 1000),
    }


if __name__ == "__main__":
    start()
    try:
        print(json.dumps(survey(), indent=1))
    except Unreadable as trouble:
        raise SystemExit(f"The index cannot be read: {trouble}") from None
