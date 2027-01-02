from __future__ import annotations

import base64
import binascii
import contextlib
import json
import logging
import re
import sqlite3
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import unquote, urlsplit

from bs4 import BeautifulSoup, Tag

sys.path.append(str(Path(__file__).resolve().parents[1]))

import beyond
import book_pages
import deep_index
import ocr_engine
import vault
import xray
from epub_pack import About, Entry, page, said, write

LOG = logging.getLogger("web pages")

A_DAY = 20
LEAST_LETTERS, MOST_BLOCKS, LONGEST_BLOCK = 400, 4000, 20_000
LONGEST_TITLE, LONGEST_NAME, MOST_NAMES = 300, 80, 6
LINE_LETTERS, WHOLE_SHARE, LINKED_SHARE = 60, 0.6, 0.6
HEADS = ("h1", "h2", "h3", "h4", "h5", "h6")
BLOCKS = frozenset((*HEADS, "p", "li", "blockquote", "figcaption", "pre", "dt", "dd", "td", "th", "caption", "div", "section", "article", "main", "ul", "ol", "dl", "table", "tr", "tbody", "thead", "figure", "aside", "details", "summary", "address", "hr"))
DROPPED = ("script", "style", "noscript", "template", "svg", "math", "form", "button", "select", "input", "textarea", "nav", "footer", "iframe", "object", "embed", "video", "audio", "canvas", "dialog", "img", "picture")
HIDDEN = '[hidden], [aria-hidden="true"], [role="navigation"], [role="banner"], [role="contentinfo"], [role="search"], [role="dialog"], [role="menu"], [role="alert"]'
ROOTS = "article, main, [role=main], [itemprop=articleBody]"
DATES = ("article:published_time", "citation_publication_date", "citation_date", "dcterms.date", "dc.date", "date", "pubdate", "datepublished")
YEAR = re.compile(r"(?<!\d)(1[5-9]\d\d|20\d\d)(?!\d)")
DAY = re.compile(r"(?<!\d)(\d{4})-(\d\d)-(\d\d)")
MARKUP = re.compile(rb"<\s*(!doctype|html|head|body|article|main|div|p)\b", re.IGNORECASE)
SPACES = re.compile(r"\s+")
FOR_MACHINES = re.compile(r"\d{4}-\d\d-\d\d([T ][\d:.]+)?( ?[+-]\d\d:?\d\d|Z)?")
REASONS = {
    "no_address": "This is not a public https address.", "robots": "The site does not allow programs to read this page.", "closed": "The site refused the library.", "not_found": "There is no page at this address.", "too_large": "The page is larger than 5 MB.",
    "no_answer": "The site did not answer.", "busy": "The library loads other files now. Try again in a minute.", "off": "The library cannot load pages from the web now.", "paid": "The page is for paying readers only.", "empty": "The page has almost no text for a program."}
LINKABLE = frozenset(("robots", "closed", "no_answer", "paid", "empty", "too_large"))
NO_SPACE = "The vault of the member is full."
ENOUGH = f"The limit is {A_DAY} pages a day. It starts again at midnight."
KNOWN = "SELECT i.* FROM items i WHERE i.owner_id=? AND i.deleted_at IS NULL AND json_extract(i.extra,'$.web_page.address') IN (?,?)"
TODAY = "SELECT count(*) FROM items WHERE owner_id=? AND created_at>=? AND json_extract(extra,'$.web_page.address') IS NOT NULL"


class Refused(Exception):
    def __init__(self, reason: str, text: str = ""):
        super().__init__(reason)
        self.reason, self.text = reason, text or REASONS.get(reason, REASONS["no_answer"])


class Read(NamedTuple):
    title: str
    authors: list[str]
    site: str
    date: str
    language: str
    blocks: list[tuple[str, str]]

    @property
    def letters(self) -> int:
        return sum(len(text) for _, text in self.blocks)


def tidy(text: Any, most: int = LONGEST_BLOCK) -> str:
    plain = "".join(letter for letter in str(text or "") if letter.isprintable() or letter.isspace())
    return SPACES.sub(" ", plain).strip()[:most]


def is_one(item: sqlite3.Row) -> bool:
    return "web_page" in json.loads(item["extra"] or "{}")


def host_of(address: str) -> str:
    return (urlsplit(address).hostname or "").removeprefix("www.")


def told_by(soup: BeautifulSoup) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for script in soup.select('script[type="application/ld+json"]')[:20]:
        with contextlib.suppress(ValueError, RecursionError):
            waiting = [json.loads(script.string or "")]
            while waiting and len(found) < 200:
                one = waiting.pop(0)
                if isinstance(one, list):
                    waiting += one
                elif isinstance(one, dict):
                    found.append(one)
                    waiting += one.get("@graph") or [] if isinstance(one.get("@graph"), list) else []
    return found


def named(value: Any) -> list[str]:
    each = value if isinstance(value, list) else [value]
    return [tidy(one.get("name") if isinstance(one, dict) else one, LONGEST_NAME + 1) for one in each if isinstance(one, (dict, str))]


def is_name(text: str, site: str) -> bool:
    return bool(text) and len(text) <= LONGEST_NAME and "://" not in text and "@" not in text and text.casefold() not in (site.casefold(), "admin", "editor", "administrator")


def blocks_of(root: Tag) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []

    def leave(tag: Tag, words: list[str], linked: int) -> None:
        text = tidy("".join(words))
        name = tag.name if tag.name in HEADS or tag.name in ("li", "blockquote", "figcaption") else "p"
        is_menu = name not in HEADS and len(text) < 3 * LINE_LETTERS and linked > LINKED_SHARE * max(1, len(text))
        if text and not is_menu and not FOR_MACHINES.fullmatch(text) and (not found or found[-1][1] != text) and len(found) < MOST_BLOCKS:
            found.append((name, text))

    def walk(tag: Tag) -> None:
        words, linked = [], 0

        def flow(part: Tag) -> None:
            nonlocal words, linked
            for one in part.children:
                if isinstance(one, Tag):
                    if one.name in BLOCKS:
                        leave(tag, words, linked)
                        words, linked = [], 0
                        walk(one)
                    elif one.name == "br":
                        words.append(" ")
                    else:
                        before = len(words)
                        flow(one)
                        linked += sum(len(word) for word in words[before:]) if one.name == "a" else 0
                elif type(one).__name__ == "NavigableString":
                    words.append(str(one))

        flow(tag)
        leave(tag, words, linked)

    walk(root)
    return found


def weight(blocks: list[tuple[str, str]]) -> int:
    return sum(len(text) for name, text in blocks if name not in HEADS and len(text) >= LINE_LETTERS)


def best_blocks(soup: BeautifulSoup) -> list[tuple[str, str]]:
    body = soup.body or soup
    for one in body.find_all("header"):
        if not one.find_parent(("article", "main")):
            one.decompose()
    whole = blocks_of(body)
    best = whole
    for root in soup.select(ROOTS)[:40]:
        part = blocks_of(root)
        if weight(part) >= WHOLE_SHARE * weight(whole) and sum(len(text) for _, text in part) < sum(len(text) for _, text in best):
            best = part
    return best


def read(data: bytes, address: str) -> Read:
    if not MARKUP.search(data[:20_000].replace(b"\x00", b"")):
        raise Refused("empty")
    try:
        return read_markup(data, address)
    except RecursionError:
        raise Refused("empty") from None


def read_markup(data: bytes, address: str) -> Read:
    soup = BeautifulSoup(data, "lxml")
    metas = {str(tag.get("property") or tag.get("name") or tag.get("itemprop") or "").lower(): tidy(tag.get("content"), 1000) for tag in reversed(soup.find_all("meta"))}
    writers = [tidy(tag.get("content"), LONGEST_NAME + 1) for tag in soup.find_all("meta", attrs={"name": re.compile("^citation_author$", re.IGNORECASE)})]
    told = told_by(soup)
    if any(str(one.get("isAccessibleForFree")).lower() == "false" for one in told):
        raise Refused("paid")
    articles = [one for one in told if one.get("headline") or "Article" in str(one.get("@type"))]
    for tag in (*soup.find_all(DROPPED), *soup.select(HIDDEN)):
        if not tag.decomposed:
            tag.decompose()
    site = metas.get("og:site_name") or next((name for one in articles for name in named(one.get("publisher")) if name), "") or host_of(address)
    site = site[:LONGEST_NAME]
    heading = soup.find("h1")
    title = metas.get("citation_title") or metas.get("og:title") or next((tidy(one.get("headline")) for one in articles if one.get("headline")), "") or tidy(heading.get_text(" ") if heading else "") or tidy(soup.title.get_text() if soup.title else "")
    title = re.sub(rf"\s*[|·•–—:-]\s*{re.escape(site)}\s*$", "", title, flags=re.IGNORECASE).strip()[:LONGEST_TITLE] or host_of(address)
    authors = [name for name in dict.fromkeys(writers or [name for one in articles for name in named(one.get("author"))] or [metas.get("author", "")]) if is_name(name, site)][:MOST_NAMES]
    dates = [metas.get(name, "") for name in DATES] + [str(one.get("datePublished") or "") for one in articles]
    date = next((said for said in dates if YEAR.search(said)), "")
    day = DAY.search(date)
    language = re.match(r"[a-z]{2,3}", str((soup.html or soup).get("lang") or "").lower()) if soup.html else None
    blocks = best_blocks(soup)
    if blocks and blocks[0][0] in HEADS and blocks[0][1].casefold() == title.casefold():
        blocks = blocks[1:]
    found = Read(title, authors, site, day[0] if day else YEAR.search(date)[1] if date else "", language[0] if language else "", blocks)
    if weight(blocks) < LEAST_LETTERS:
        raise Refused("empty")
    return found


def body_of(one: Read, address: str, today: str) -> tuple[str, list[Entry]]:
    parts = [f'<h1 id="top">{said(one.title)}</h1>', f'<p class="author">{said(" · ".join(filter(None, (", ".join(one.authors), one.date))))}</p>' if one.authors or one.date else "", f'<p class="author"><a href="{said(address)}">{said(one.site)}</a> · {said(today)}</p>']
    entries, listing = [Entry(one.title, "page.xhtml#top", [])], []

    def close() -> None:
        if listing:
            parts.append(f'<ul>{"".join(listing)}</ul>')
            listing.clear()

    for name, text in one.blocks:
        if name == "li":
            listing.append(f"<li>{said(text)}</li>")
            continue
        close()
        if name in HEADS:
            mark, level = f"h{len(entries)}", max(2, int(name[1]))
            parts.append(f'<h{level} id="{mark}">{said(text)}</h{level}>')
            entries.append(Entry(text[:LONGEST_TITLE], f"page.xhtml#{mark}", []))
        elif name == "blockquote":
            parts.append(f'<blockquote class="cite"><p>{said(text)}</p></blockquote>')
        else:
            parts.append(f"<p>{said(text)}</p>")
    close()
    return "\n".join(filter(None, parts)), entries


def ask(context, user, address: str) -> tuple[str, bytes]:
    try:
        status, answer, _ = beyond.ask_service(context, user, "page", {"address": address})
    except (OSError, ValueError):
        raise Refused("no_answer") from None
    if status != 200 or not isinstance(answer, dict):
        raise Refused("off")
    if answer.get("refused"):
        raise Refused(str(answer["refused"]))
    try:
        return str(answer["address"]), base64.b64decode(answer["data"], validate=True)
    except (KeyError, TypeError, binascii.Error):
        raise Refused("no_answer") from None


def file_name(title: str, ending: str) -> str:
    return (re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", title).strip(" .")[:120] or "page") + ending


def known(conn: sqlite3.Connection, user_id: int, *addresses: str) -> sqlite3.Row | None:
    return conn.execute(KNOWN, (user_id, addresses[0], addresses[-1])).fetchone()


def keep(context, conn: sqlite3.Connection, user, address: str, name: str = "") -> tuple[str, bool]:
    if here := known(conn, user["id"], address):
        return here["id"], False
    if conn.execute(TODAY, (user["id"], deep_index.stamp(deep_index.day()[0]))).fetchone()[0] >= A_DAY:
        raise Refused("enough", ENOUGH)
    conn.rollback()
    last, data = ask(context, user, address)
    if here := known(conn, user["id"], last):
        return here["id"], False
    conn.rollback()
    item_id, now = str(uuid.uuid4()), datetime.now(timezone.utc)
    mark = {"web_page": {"address": last, "kept_at": context.now_iso()}}
    with vault.arriving(context, item_id) as path:
        if data.startswith(b"%PDF-"):
            ending, title = ".pdf", tidy(name, LONGEST_TITLE) or tidy(unquote(urlsplit(last).path.rsplit("/", 1)[-1]).rsplit(".", 1)[0].replace("-", " ").replace("_", " "), LONGEST_TITLE) or host_of(last)
            file = vault.write(path, [data])
            details = {"title": title, "publisher": host_of(last), "metadata_state": "queued"}
        else:
            one = read(data, last)
            ending, title = ".epub", one.title
            body, entries = body_of(one, last, f"{now.day} {now:%B %Y}")
            write(path, About(title, one.authors, one.language, publisher=one.site, year=one.date[:4]), [("page.xhtml", page(title, body, one.language), True)], entries, {})
            file = vault.write(path.with_name(path.name + "-"), [path.read_bytes()])
            details = {"title": title, "authors": json.dumps(one.authors, ensure_ascii=False), "publisher": one.site, "journal_name": one.site, "year": int(one.date[:4]) if one.date else None, "language": one.language or None, "metadata_state": "ready"}
            mark["web_page"] |= {"date": one.date} if one.date else {}
        try:
            kept = vault.store(context, conn, user, item_id, file, file_name(title, ending), {"kind": "journal", **details, "visibility": "private", "extra": json.dumps(mark, ensure_ascii=False)}, by="web page")
        except vault.Refused as wrong:
            raise Refused(wrong.reason, NO_SPACE if wrong.reason == "no_space" else REASONS.get(wrong.reason, REASONS["empty"])) from None
        finally:
            with contextlib.suppress(OSError):
                file.path.unlink(missing_ok=True)
    read_now(context, conn, kept.item_id)
    return kept.item_id, True


def read_now(context, conn: sqlite3.Connection, item_id: str) -> None:
    row = conn.execute("SELECT storage_key, sha256, extension FROM item_files WHERE item_id=?", (item_id,)).fetchone()
    conn.rollback()
    if not row or not book_pages.is_made(context.DATA_DIR) or row["extension"] == "pdf" and not (Path(context.DATA_DIR) / "ocr" / ocr_engine.RELEASE).is_dir():
        return
    try:
        pages = xray.pages_of(xray.Stored(row["sha256"], Path(context._long_path(context.resolve_storage_path(row["storage_key"]))), row["extension"]), context.DATA_DIR)
        if sum(map(len, pages)) < LEAST_LETTERS:
            return
        with contextlib.closing(book_pages.connect(context.DATA_DIR)) as index:
            book_pages.add(index, row["sha256"], pages, datetime.now(timezone.utc).timestamp())
    except Exception as trouble:
        LOG.warning("a kept page waits for the worker: %s", type(trouble).__name__)
