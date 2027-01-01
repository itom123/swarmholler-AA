from __future__ import annotations

import contextlib
import hashlib
import html.entities
import posixpath
import re
import zipfile
import zlib
from collections import Counter
from functools import cached_property
from pathlib import Path
from typing import BinaryIO, Iterator, NamedTuple
from urllib.parse import SplitResult, unquote, urlsplit

from lxml import etree
from lxml import html as loose

XHTML = "http://www.w3.org/1999/xhtml"
SVG = "http://www.w3.org/2000/svg"
MATHML = "http://www.w3.org/1998/Math/MathML"
XLINK = "{http://www.w3.org/1999/xlink}href"
SPACES = {"": "", "epub": "http://www.idpf.org/2007/ops", "xlink": "http://www.w3.org/1999/xlink", "xml": "http://www.w3.org/XML/1998/namespace"}
NAME = re.compile(r"(?!xmlns$)[A-Za-z_][A-Za-z0-9_.-]*")
UNFIT = re.compile(r"[^\t\n\r -\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
OUTSIDE = SplitResult("none", "", "", "", "")
PACKINGS = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
DAMAGE = (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, ValueError)
NOT_A_PAGE = (etree.ParserError, etree.XMLSyntaxError, ValueError)
MOST_FILES = 50_000
MOST_BYTES = 4 * 1024 ** 3
MOST_FILE = 64 * 1024 ** 2
MOST_DOCUMENT = 16 * 1024 ** 2
READ_BYTES = 16 * 1024
FONT_LOCKS = {"http://www.idpf.org/2008/embedding": 1040, "http://ns.adobe.com/pdf/enc#RC": 1024}
RIGHT_TO_LEFT = re.compile(r"(?:ar|he|iw|fa|ur|yi)\b", re.I)
BLOCKS = {
    "p", "li", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6", "dt", "dd", "figcaption", "caption", "blockquote", "div", "pre",
    "section", "aside", "body", "center", "figure",
}
UNSEEN = {"script", "style", "head", "title", "noscript", "template", "rt", "rp"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
CLOSED_AT_ONCE = re.compile(rb"<(?!(?:%s)\b)([A-Za-z][\w:.-]*)((?:\s[^<>]*)?)/>" % "|".join(sorted(VOID)).encode())
PICTURES = {"img", "image"}
PROGRAM_SIGNS = re.compile(r"[{}();=<>\[\]_$#]")
WORD = re.compile(r"[^\W\d_]{2,}")
XML_ENTITIES = {"amp", "lt", "gt", "quot", "apos"}
ENTITY = re.compile(rb"&([A-Za-z][A-Za-z0-9]*);")

PICTURES_BESIDE_WORDS = 15
MANY_FORMULAS = 3
MANY_PICTURE_FORMULAS = 3
MANY_TABLE_PICTURES = 5
MANY_PICTURES = 60
FEW_WORDS_EACH = 45
MANY_LISTINGS = 3
MANY_PROGRAM_SIGNS = 20
MOST_WORDS_LOST = 0.03


class Unreadable(Exception):
    pass


class Entry(NamedTuple):
    title: str
    depth: int
    name: str
    mark: str


class Picture(NamedTuple):
    name: str
    in_table: bool
    beside: int


class Holdings(NamedTuple):
    words: Counter
    pictures: list[Picture]
    formulas: int
    listings: int
    program_signs: int


def local(element) -> str:
    return element.tag.rpartition("}")[2].rpartition(":")[2].lower() if isinstance(element.tag, str) else ""


def words(text: str) -> list[str]:
    return WORD.findall(text.lower())


def split(address: str) -> SplitResult:
    try:
        return urlsplit(address)
    except ValueError:
        return OUTSIDE


def _character(found: re.Match) -> bytes:
    name = found[1].decode("ascii")
    sign = html.entities.html5.get(f"{name};")
    if name in XML_ENTITIES or not sign:
        return found[0]
    return "".join(f"&#{ord(letter)};" for letter in sign).encode("ascii")


def without_names(data: bytes) -> bytes:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        data = re.sub(r"^\s*<\?xml[^>]*\?>", "", data.decode("utf-16", "replace")).encode("utf-8")
    return ENTITY.sub(_character, data)


def parsed(data: bytes, forgiving: bool = True):
    return etree.fromstring(data, etree.XMLParser(recover=forgiving, resolve_entities=False, no_network=True, huge_tree=True))


def well_formed(data: bytes) -> bytes:
    data = without_names(data)
    with contextlib.suppress(etree.XMLSyntaxError):
        root = parsed(data, forgiving=False)
        if _is_drawing(root) or root.tag == f"{{{XHTML}}}html" and root.find(f"{{{XHTML}}}body") is not None:
            return data
    return etree.tostring(_copy_of(_as_page(_forgiven(data))), encoding="utf-8", xml_declaration=True)


def _is_drawing(root) -> bool:
    return root is not None and root.tag == f"{{{SVG}}}svg"


def _as_page(root):
    if _is_drawing(root):
        return root
    whole = root if root is not None and local(root) == "html" else etree.Element("html")
    if not any(local(part) == "body" for part in whole):
        parts = [part for part in whole if local(part) != "head"] if whole is root else [] if root is None else [root]
        etree.SubElement(whole, "body").extend(parts)
    return whole


def _copy_of(root):
    etree.strip_elements(root, etree.Comment, etree.ProcessingInstruction, etree.Entity, with_tail=False)
    copies: dict = {}
    for element in root.iter():
        space, _, name = element.tag.lstrip("{").rpartition("}")
        space, name = (space, name) if space in (SVG, MATHML) else (XHTML, local(element))
        tag = f"{{{space}}}{name if NAME.fullmatch(name) else 'span'}"
        above = copies.get(element.getparent())
        copy = copies[element] = etree.Element(tag, nsmap={None: space}) if above is None else etree.SubElement(above, tag)
        copy.text, copy.tail = (UNFIT.sub("", words or "") for words in (element.text, element.tail))
        for full, value in element.items():
            space, _, name = full.lstrip("{").rpartition("}" if full.startswith("{") else ":")
            space = SPACES.get(space, space)
            if NAME.fullmatch(name) and space in SPACES.values():
                copy.set(f"{{{space}}}{name}" if space else name, UNFIT.sub("", value))
    return copies[root]


def _letters(text: str | None) -> int:
    return len("".join((text or "").split()))


def _body_of(root):
    return next((element for element in root.iter() if local(element) == "body"), None)


def _shown_letters(root) -> int:
    body = _body_of(root) if root is not None else None
    if body is None:
        return -1
    total, waiting = 0, [body]
    while waiting:
        element = waiting.pop()
        if not local(element) or local(element) in VOID | UNSEEN:
            continue
        total += _letters(element.text) + sum(_letters(part.tail) for part in element)
        waiting.extend(element)
    return total


def _forgiven(data: bytes):
    with contextlib.suppress(etree.XMLSyntaxError):
        strict = parsed(data, forgiving=False)
        if _body_of(strict) is not None:
            return strict
    ways = []
    for read in (parsed, lambda text: loose.document_fromstring(CLOSED_AT_ONCE.sub(rb"<\1\2></\1>", text))):
        try:
            ways.append(read(data))
        except NOT_A_PAGE:
            continue
    drawings = [way for way in ways if _is_drawing(way)]
    return drawings[0] if drawings else max(ways, key=_shown_letters, default=None)


class Epub:
    def __init__(self, book: Path | BinaryIO):
        try:
            self.archive = zipfile.ZipFile(book)
        except DAMAGE as problem:
            raise Unreadable(f"the package cannot be read: {type(problem).__name__}") from problem
        entries = self.archive.infolist()
        if len(entries) > MOST_FILES or sum(entry.file_size for entry in entries) > MOST_BYTES:
            raise Unreadable("the file is too large")
        self.names = {entry.filename: entry for entry in entries}
        self.any_case = {name.lower(): name for name in self.names}
        box = self._tree("META-INF/container.xml")
        self.package_name = unquote(box.xpath("string(//*[local-name()='rootfile']/@full-path)")) if box is not None else ""
        self.package = self._tree(self.package_name)
        if self.package is None:
            raise Unreadable("the package cannot be read")
        self.items = {item.get("id"): item for item in self.find("item") if item.get("href")}

    def close(self) -> None:
        self.archive.close()

    def __enter__(self) -> Epub:
        return self

    def __exit__(self, *_) -> None:
        self.close()

    def find(self, name: str) -> list:
        return self.package.xpath(f"//*[local-name()='{name}']")

    def real_name(self, name: str) -> str | None:
        return name if name in self.names else self.any_case.get(name.lower())

    def beside(self, base: str, address: str) -> str:
        return posixpath.normpath(posixpath.join(posixpath.dirname(base), unquote(split(address).path)))

    def _unpacked(self, name: str, most: int) -> bytes:
        entry, data = self.names[name], bytearray()
        entry.CRC = None
        if entry.compress_type in PACKINGS and entry.file_size <= most:
            with contextlib.suppress(*DAMAGE), self.archive.open(entry) as file:
                while piece := file.read(READ_BYTES):
                    data += piece
        return bytes(data)

    def _tree(self, name: str | None):
        with contextlib.suppress(etree.XMLSyntaxError):
            return parsed(without_names(self._unpacked(name, MOST_DOCUMENT))) if name in self.names else None

    def read(self, name: str) -> bytes:
        data = self._unpacked(name, MOST_FILE)
        kind = self.locks.get(name)
        if not kind:
            return data
        reach = FONT_LOCKS[kind]
        key = self._font_key(kind)
        return bytes(value ^ key[k % len(key)] for k, value in enumerate(data[:reach])) + data[reach:]

    def _font_key(self, kind: str) -> bytes:
        wanted = self.package.get("unique-identifier")
        marks = [mark for mark in self.find("identifier") if mark.text]
        mark = next((mark for mark in marks if mark.get("id") == wanted), marks[0] if marks else None)
        name = re.sub(r"\s", "", mark.text) if mark is not None else ""
        if "adobe" not in kind:
            return hashlib.sha1(name.encode("utf-8")).digest()
        digits = re.sub(r"[^0-9a-f]", "", name.lower().removeprefix("urn:uuid:"))
        return bytes.fromhex(digits[:32]) if len(digits) >= 32 else b"\0"

    @cached_property
    def locks(self) -> dict[str, str]:
        listed = self._tree(self.real_name("META-INF/encryption.xml"))
        locks: dict[str, str] = {}
        for entry in listed.xpath("//*[local-name()='EncryptedData']") if listed is not None else []:
            kind = entry.xpath("string(*[local-name()='EncryptionMethod']/@Algorithm)")
            name = self.real_name(unquote(entry.xpath("string(.//*[local-name()='CipherReference']/@URI)")))
            if kind not in FONT_LOCKS:
                raise Unreadable("the file is locked")
            if name:
                locks[name] = kind
        return locks

    def _said(self, name: str) -> str:
        return next((" ".join(element.text.split()) for element in self.find(name) if element.text and element.text.strip()), "")

    @cached_property
    def language(self) -> str:
        return self._said("language")

    @cached_property
    def title(self) -> str:
        return self._said("title")

    @cached_property
    def fixed(self) -> bool:
        metas = self.find("meta")
        if any(meta.get("property") == "rendition:layout" and (meta.text or "").strip() == "pre-paginated" for meta in metas):
            return True
        return any(meta.get("name") == "fixed-layout" and (meta.get("content") or "").strip().lower() in ("true", "yes") for meta in metas)

    @cached_property
    def stated_size(self) -> tuple[float, float] | None:
        said = next((meta.get("content") or "" for meta in self.find("meta") if meta.get("name") == "original-resolution"), "")
        found = re.fullmatch(r"\s*0*([1-9]\d*)\s*x\s*0*([1-9]\d*)\s*", said)
        return (float(found[1]), float(found[2])) if found else None

    @cached_property
    def right_to_left(self) -> bool:
        way = next((spine.get("page-progression-direction") for spine in self.find("spine") if spine.get("page-progression-direction")), "")
        return way == "rtl" or way != "ltr" and bool(RIGHT_TO_LEFT.match(self.language))

    @cached_property
    def spine(self) -> list[tuple[str, bool]]:
        found: dict[str, bool] = {}
        for entry in self.find("itemref"):
            item = self.items.get(entry.get("idref"))
            name = item is not None and self.real_name(self.beside(self.package_name, item.get("href")))
            if name and name not in found and re.search(r"html|xml", item.get("media-type") or "html"):
                found[name] = entry.get("linear") != "no"
        return list(found.items())

    @property
    def chapters(self) -> list[str]:
        return [name for name, in_order in self.spine if in_order]

    @cached_property
    def cover(self) -> str | None:
        named = next((meta.get("content") for meta in self.find("meta") if meta.get("name") == "cover"), None)
        item = next((item for item in self.items.values() if "cover-image" in (item.get("properties") or "").split()), self.items.get(named))
        if item is None or not (item.get("media-type") or "").startswith("image/"):
            return None
        return self.real_name(self.beside(self.package_name, item.get("href")))

    @cached_property
    def cover_picture(self) -> str | None:
        if self.cover:
            return self.cover
        address = next((entry.get("href") for entry in self.find("reference") if (entry.get("type") or "").lower() == "cover" and entry.get("href")), None)
        name = self.real_name(self.beside(self.package_name, address)) if address else None
        if not name or name.lower().endswith((".jpg", ".jpeg", ".png", ".gif", ".webp")):
            return name
        page = self.page(name)
        shown = {self._address(name, element) for element in page.iter() if local(element) in PICTURES} if page is not None else set()
        return next(iter(shown)) if len(shown) == 1 and shown <= self.names.keys() else None

    def shows(self, name: str, picture: str) -> bool:
        page = self.page(name)
        return page is not None and any(self._address(name, element) == picture for element in page.iter() if local(element) in PICTURES)

    def _address(self, name: str, element) -> str:
        address = element.get("src") or element.get(XLINK) or element.get("href") or ""
        if split(address).scheme:
            return address
        found = self.beside(name, address)
        return self.real_name(found) or found

    def page(self, name: str):
        if self.names[name].file_size > MOST_DOCUMENT:
            raise Unreadable("a page is too large")
        return _forgiven(without_names(self.read(name)))

    @property
    def documents(self) -> list[str]:
        listed = [(self.real_name(self.beside(self.package_name, item.get("href"))), item.get("media-type")) for item in self.find("item") if item.get("href")]
        return [name for name, kind in listed if name and (kind == "application/xhtml+xml" or name.lower().endswith((".html", ".xhtml", ".htm")))]

    def plain_text(self, name: str) -> str:
        data = self.read(name) if self.names[name].file_size <= MOST_DOCUMENT else b""
        try:
            body = loose.document_fromstring(without_names(data), parser=loose.HTMLParser(encoding="utf-8")).find("body")
        except NOT_A_PAGE:
            return ""
        lines = body.xpath(".//text()[not(ancestor::script or ancestor::style or ancestor::template)]") if body is not None else []
        return "\n".join(filter(None, map(str.strip, lines)))

    @cached_property
    def contents(self) -> list[Entry]:
        return self._from_navigation() or self._from_ncx()

    def _entry(self, base: str, address: str, title: str, depth: int) -> Entry | None:
        there = split(address)
        name = None if there.scheme else self.real_name(self.beside(base, address)) if there.path else base
        title = " ".join(title.split())
        return Entry(title, depth, name, unquote(there.fragment)) if name and title else None

    def _from_navigation(self) -> list[Entry]:
        item = next((item for item in self.items.values() if "nav" in (item.get("properties") or "").split()), None)
        name = item is not None and self.real_name(self.beside(self.package_name, item.get("href")))
        page = self.page(name) if name else None
        if page is None:
            return []
        lists = [element for element in page.iter() if local(element) == "nav"]
        kind = "{http://www.idpf.org/2007/ops}type"
        chosen = next((element for element in lists if "toc" in (element.get(kind) or element.get("epub:type") or element.get("role") or "")), lists[0] if lists else None)
        found: list[Entry] = []

        def follow(rows, depth: int) -> None:
            for row in rows:
                if local(row) != "li":
                    continue
                links = [part for part in row.iter() if local(part) == "a" and part.get("href") and next(above for above in part.iterancestors() if local(above) == "li") is row]
                entry = self._entry(name, links[0].get("href"), "".join(links[0].itertext()), depth) if links else None
                if entry:
                    found.append(entry)
                for part in row:
                    if local(part) == "ol":
                        follow(part, depth + bool(entry))

        first = next((element for element in chosen.iter() if local(element) == "ol"), None) if chosen is not None else None
        follow(first if first is not None else [], 0)
        return found

    def _from_ncx(self) -> list[Entry]:
        wanted = next((spine.get("toc") for spine in self.find("spine") if spine.get("toc")), None)
        item = self.items.get(wanted)
        if item is None:
            item = next((item for item in self.items.values() if "ncx" in (item.get("media-type") or "")), None)
        name = item is not None and self.real_name(self.beside(self.package_name, item.get("href")))
        page = self._tree(name or None)
        found: list[Entry] = []

        def follow(parent, depth: int) -> None:
            for point in parent:
                if local(point) != "navpoint":
                    continue
                address = point.xpath("string(*[local-name()='content']/@src)")
                entry = self._entry(name, address, point.xpath("string(*[local-name()='navLabel'])"), depth) if address else None
                if entry:
                    found.append(entry)
                follow(point, depth + bool(entry))

        for table in page.iter() if page is not None else []:
            if local(table) == "navmap":
                follow(table, 0)
        return found

    def pages(self) -> Iterator[tuple[str, object]]:
        for name in self.chapters:
            page = self.page(name)
            if page is not None:
                yield name, next((element for element in page.iter() if local(element) == "body"), page)

    @cached_property
    def holdings(self) -> Holdings:
        found, pictures = Counter(), []
        formulas = listings = program_signs = 0
        for name, body in self.pages():
            is_list = any(local(element) == "nav" for element in body.iter())
            for element in body.iter():
                tag = local(element)
                if tag == "math":
                    formulas += 1
                elif tag == "pre":
                    listings += 1
                elif tag == "code":
                    program_signs += bool(PROGRAM_SIGNS.search("".join(element.itertext())))
                elif tag in PICTURES:
                    pictures.append(self._picture(name, element))
                if tag in BLOCKS and not is_list and not any(local(part) in BLOCKS for part in element.iterdescendants()) and not any(local(above) in UNSEEN for above in element.iterancestors()):
                    found.update(words("".join(element.itertext())))
        return Holdings(found, pictures, formulas, listings, program_signs)

    def _picture(self, name: str, element) -> Picture:
        above = list(element.iterancestors())
        around = next((part for part in above if local(part) in BLOCKS), element)
        return Picture(self._address(name, element), any(local(part) in ("td", "th") for part in above), len(" ".join("".join(around.itertext()).split())))


def shown_by_the_file(epub: Epub) -> str | None:
    if epub.fixed:
        return "fixed pages"
    held = epub.holdings
    if held.formulas >= MANY_FORMULAS:
        return "formulas"
    if len({picture.name for picture in held.pictures if picture.in_table}) >= MANY_TABLE_PICTURES:
        return "pictures in tables"
    if len(held.pictures) > MANY_PICTURES and held.words.total() < FEW_WORDS_EACH * len(held.pictures):
        return "more pictures than words"
    if held.listings >= MANY_LISTINGS or held.program_signs >= MANY_PROGRAM_SIGNS:
        return "program code"
    return None


def shown_by_the_story(epub: Epub, text: str, pictures: list[str]) -> str | None:
    held = epub.holdings
    kept = {name.lower() for name in pictures}
    signs = {picture.name for picture in held.pictures if picture.name.lower() not in kept and picture.beside > PICTURES_BESIDE_WORDS and not picture.in_table}
    if len(signs) >= MANY_PICTURE_FORMULAS:
        return "formulas as pictures"
    lost = (held.words - Counter(words(text))).total()
    if lost > MOST_WORDS_LOST * max(1, held.words.total()):
        return "missing words"
    return None
