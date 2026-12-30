from __future__ import annotations

import base64
import binascii
import json
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
from epub_pack import About, Entry, page, said, write  # noqa: E402

LINK = "{http://www.w3.org/1999/xlink}href"
MOST_BYTES = 512 * 1024 ** 2
BREAK = re.compile(r"^\W*$")
INLINE = {"strong": "strong", "emphasis": "em", "strikethrough": "s", "sub": "sub", "sup": "sup", "code": "code"}
ENDINGS = {b"\xff\xd8\xff": ".jpg", b"\x89PNG": ".png", b"GIF8": ".gif", b"RIFF": ".webp"}
NUMBERED = re.compile(r"(?i)(?:глава|часть|книга|раздел|том|розділ|частина)\s+[\w-]+(?:\s\w+)?")
NOTES = ("notes", "comments", "footnotes")
SECTION_FILES = 2
UNFIT = re.compile("[^\t\n\r -\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


class Unreadable(Exception):
    pass


def local(element) -> str:
    return element.tag.rpartition("}")[2].lower() if isinstance(element.tag, str) else ""


def words(element) -> str:
    return " ".join("".join(element.itertext()).split()) if element is not None else ""


def children(element, *names: str) -> list:
    return [one for one in element if local(one) in names] if element is not None else []


def child(element, *path: str):
    for name in path:
        element = next(iter(children(element, name)), None)
    return element


def contents(source: Path) -> bytes:
    if zipfile.is_zipfile(source):
        with zipfile.ZipFile(source) as archive:
            books = [entry for entry in archive.infolist() if entry.filename.lower().endswith(".fb2") and entry.file_size <= MOST_BYTES]
            if not books:
                raise Unreadable("the archive has no FB2 file")
            return archive.read(max(books, key=lambda entry: entry.file_size))
    return source.read_bytes()


def parsed(data: bytes):
    try:
        return ET.fromstring(data)
    except (ET.ParseError, LookupError, ValueError):
        named = re.search(rb"""<\?xml[^>]*encoding=["']([\w-]+)""", data[:200])
        coding = named[1].decode() if named else "utf-8"
        try:
            text = data.decode(coding, "replace")
        except LookupError:
            text = data.decode("utf-8", "replace")
        text = re.sub(r"^\ufeff?\s*<\?xml[^>]*\?>", "", UNFIT.sub("", text))
        text = re.sub(r"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)", "&amp;", text)
        text = re.sub(r"<(?![/?!A-Za-z])", "&lt;", text)
        try:
            return ET.fromstring(text)
        except ET.ParseError as exc:
            raise Unreadable(f"the FB2 file is damaged: {exc}") from exc


def person(element) -> str:
    parts = [words(child(element, name)) for name in ("first-name", "middle-name", "last-name")]
    return " ".join(part for part in parts if part) or words(child(element, "nickname"))


def about_of(root) -> About:
    title, print_, series = child(root, "description", "title-info"), child(root, "description", "publish-info"), child(root, "description", "title-info", "sequence")
    date, isbn = child(title, "date"), re.sub(r"[^0-9Xx]", "", words(child(print_, "isbn")).split(",")[0])
    year = re.search(r"\d{4}", words(child(print_, "year")) or (date.get("value", "") if date is not None else "") + " " + words(date))
    return About(
        title=words(child(title, "book-title")) or words(child(print_, "book-name")), authors=[name for one in children(title, "author") if (name := person(one))],
        language=words(child(title, "lang")).lower(), translators=[name for one in children(title, "translator") if (name := person(one))],
        publisher=words(child(print_, "publisher")), year=year[0] if year else "", isbn=isbn if len(isbn) in (10, 13) else "", description=words(child(title, "annotation")),
        series=series.get("name", "") if series is not None else "", volume=series.get("number", "") if series is not None else "")


class Book:
    def __init__(self, root):
        self.root, self.about = root, about_of(root)
        self.pictures: dict[str, bytes] = {}
        self.named: dict[str, str] = {}
        self.where: dict[str, str] = {}
        self.pages: list[tuple[str, str, bool]] = []
        self.count = self.marks = 0
        self.gap = False
        self.here = ""
        self.back: dict[str, str] = {}
        for number, binary in enumerate(children(root, "binary")):
            self.keep(binary, number)
        bodies = children(root, "body")
        if not bodies:
            raise Unreadable("the FB2 file has no text")
        self.texts = [body for number, body in enumerate(bodies) if not number or (body.get("name") or "").lower() not in NOTES]
        self.asides = [body for body in bodies if body not in self.texts]
        self.notes = {one.get("id") for body in self.asides for one in body.iter() if one.get("id")}

    def keep(self, binary, number: int) -> None:
        try:
            data = base64.b64decode(re.sub(r"[^A-Za-z0-9+/=]", "", binary.text or ""), validate=False)
        except (binascii.Error, ValueError):
            return
        ending = next((ending for start, ending in ENDINGS.items() if data.startswith(start)), None)
        if ending and binary.get("id"):
            name = f"images/{number:04d}{ending}"
            self.pictures[name], self.named[binary.get("id")] = data, name

    def picture(self, element) -> str:
        return self.named.get((element.get(LINK) or element.get("href") or next((value for name, value in element.items() if name.endswith("href")), "")).lstrip("#"), "")

    def inline(self, element) -> str:
        made = said_as_is(element.text)
        for one in element:
            kind, inner = local(one), ""
            if kind == "image":
                name = self.picture(one)
                inner = f'<img src="{name}" alt="{said(one.get("alt") or "")}"/>' if name else ""
            elif kind == "a":
                inner = self.link(one)
            elif kind in INLINE:
                inner = f"<{INLINE[kind]}>{self.inline(one)}</{INLINE[kind]}>"
            else:
                inner = self.inline(one)
            made += inner + said_as_is(one.tail)
        return made

    def link(self, element) -> str:
        address = next((value for name, value in element.items() if name.endswith("href")), "")
        inner = self.inline(element)
        if address.startswith("#"):
            to = address[1:]
            if to in self.notes:
                mark = f"r{len(self.back) + 1}"
                self.back.setdefault(to, f"{self.here}#{mark}")
                return f'<a epub:type="noteref" role="doc-noteref" id="{mark}" href="notes.xhtml#{said(to)}"><sup>{re.sub(r"</?sup>", "", inner).strip(" []{}()") or "*"}</sup></a>'
            return f'<a href="{{to:{said(to)}}}">{inner}</a>'
        return f'<a href="{said(address)}">{inner}</a>' if re.match(r"(?i)https?://|mailto:", address) else inner

    def marked(self, element) -> str:
        if name := element.get("id"):
            self.where.setdefault(name, self.here)
            return f' id="{said(name)}"'
        return ""

    def paragraph(self, element, kind: str = "") -> str:
        inner = self.inline(element).strip()
        if not inner:
            self.gap = True
            return ""
        names = " ".join(name for name in (kind, "gap" if self.gap else "") if name)
        self.gap = False
        return f"<p{self.marked(element)}{f' class={chr(34)}{names}{chr(34)}' if names else ''}>{inner}</p>\n"

    def heading(self, element, level: int, mark: str = "") -> str:
        self.gap = False
        lines = [inner for one in children(element, "p") if (inner := self.inline(one).strip())]
        if len(lines) > 1 and NUMBERED.fullmatch(lines[0]):
            lines[0] += "."
        return f"<h{min(level, 6)}{mark}>{'<br/>'.join(lines)}</h{min(level, 6)}>\n" if lines else ""

    def poem(self, element) -> str:
        made = "".join(self.heading(one, 5) for one in children(element, "title"))
        made += "".join(f'<blockquote class="epigraph">{self.blocks(one, 5)}</blockquote>\n' for one in children(element, "epigraph"))
        for one in element:
            if local(one) == "stanza":
                self.gap = False
                made += "".join(self.heading(part, 6) for part in children(one, "title"))
                made += '<div class="stanza">' + "".join(self.paragraph(line, "verse") for line in children(one, "subtitle", "v")) + "</div>\n"
            elif local(one) in ("text-author", "date"):
                made += self.paragraph(one, "author")
        self.gap = False
        return f'<div class="poem"{self.marked(element)}>{made}</div>\n'

    def table(self, element) -> str:
        rows = ""
        for row in children(element, "tr"):
            cells = ""
            for cell in children(row, "td", "th"):
                spans = "".join(f' {name}="{int(cell.get(name))}"' for name in ("colspan", "rowspan") if (cell.get(name) or "").isdigit())
                cells += f"<{local(cell)}{spans}>{self.inline(cell).strip()}</{local(cell)}>"
            rows += f"<tr>{cells}</tr>"
        self.gap = False
        return f"<table{self.marked(element)}>{rows}</table>\n"

    def blocks(self, element, level: int) -> str:
        made = ""
        for one in element:
            kind = local(one)
            if kind == "p":
                made += self.paragraph(one)
            elif kind == "empty-line":
                self.gap = True
            elif kind == "subtitle":
                text = words(one)
                self.gap = False
                made += "<hr/>\n" if BREAK.match(text) else f"<h{min(level + 1, 6)}{self.marked(one)}>{self.inline(one).strip()}</h{min(level + 1, 6)}>\n"
            elif kind == "image":
                if name := self.picture(one):
                    title = one.get("title")
                    made += f'<figure{self.marked(one)}><img src="{name}" alt="{said(one.get("alt") or "")}"/>{f"<figcaption>{said(title)}</figcaption>" if title else ""}</figure>\n'
                self.gap = False
            elif kind == "poem":
                made += self.poem(one)
            elif kind == "cite":
                self.gap = False
                made += f'<blockquote class="cite"{self.marked(one)}>\n{self.blocks(one, level)}</blockquote>\n'
                self.gap = False
            elif kind == "epigraph":
                made += f'<blockquote class="epigraph" epub:type="epigraph"{self.marked(one)}>\n{self.blocks(one, level)}</blockquote>\n'
                self.gap = False
            elif kind == "text-author":
                made += self.paragraph(one, "author")
            elif kind == "annotation":
                made += f'<div class="annotation">{self.blocks(one, level)}</div>\n'
            elif kind == "table":
                made += self.table(one)
        return made

    def fresh(self, kind: str = "part") -> str:
        self.count += 1
        self.here = f"{kind}{self.count:04d}.xhtml"
        return self.here

    def add(self, title: str, made: str, kind: str = "", name: str = "") -> None:
        if re.sub(r"<(?!img)[^>]*>|\s", "", made):
            self.pages.append((self.here, page(title or self.about.title, made, self.about.language, kind, name), True))

    def opened(self, element, level: int) -> tuple[str, str, str]:
        title, name = child(element, "title"), element.get("id")
        if name:
            self.where.setdefault(name, self.here)
        self.marks += 1
        mark = f"s{self.marks}"
        if title is None:
            self.gap = True
        head = self.heading(title, level, f' id="{mark}"') if title is not None else ""
        made = f"<section{f' id={chr(34)}{said(name)}{chr(34)}' if name else ''}>\n" + head + self.blocks(element, level)
        return made, words_of_title(title) if head else "", f"{self.here}#{mark}"

    def section(self, element, level: int) -> list[Entry]:
        inner = children(element, "section")
        self.fresh()
        made, text, address = self.opened(element, level)
        below: list[Entry] = []
        if level < SECTION_FILES and any(child(one, "title") is not None for one in inner):
            self.add(text, made + "</section>")
            for one in inner:
                below += self.section(one, level + 1)
        else:
            for one in inner:
                part, more = self.within(one, level + 1)
                made, below = made + part, below + more
            self.add(text, made + "</section>")
        return [Entry(text, address, below)] if text else below

    def within(self, element, level: int) -> tuple[str, list[Entry]]:
        made, text, address = self.opened(element, level)
        below: list[Entry] = []
        for one in children(element, "section"):
            part, more = self.within(one, level + 1)
            made, below = made + part, below + more
        return made + "</section>\n", [Entry(text, address, below)] if text else below

    def front(self) -> str:
        cover = child(self.root, "description", "title-info", "coverpage", "image")
        name = self.picture(cover) if cover is not None else ""
        if name:
            self.here = "cover.xhtml"
            self.add("Cover", f'<div class="cover"><img src="{name}" alt="Cover"/></div>', "cover", "cover")
        self.here = "titlepage.xhtml"
        about = self.about
        made = f'<p class="author-name">{said(", ".join(about.authors))}</p>' if about.authors else ""
        made += f'<h1 class="title">{said(about.title)}</h1>' if about.title else ""
        for line in (f"{about.series} {about.volume}".strip(), ", ".join(about.translators), ", ".join(one for one in (about.publisher, about.year) if one)):
            made += f"<p>{said(line)}</p>" if line else ""
        self.add(about.title, made, "titlepage", "titlepage")
        return name

    def aside(self) -> None:
        self.here = "notes.xhtml"
        made = ""
        for body in self.asides:
            for one in body.iter():
                if local(one) != "section" or not one.get("id"):
                    continue
                name = one.get("id")
                self.gap = False
                number = words_of_title(child(one, "title")).strip(" []{}().") or "*"
                inner = self.blocks(one, 5)
                if back := self.back.get(name):
                    label = f'<a href="{back}" role="doc-backlink">{said(number)}</a> '
                    inner = re.sub(r"<p([^>]*)>", lambda found: f"<p{found[1]}>{label}", inner, count=1) if "<p" in inner else f"<p>{label}</p>{inner}"
                made += f'<aside epub:type="footnote" role="doc-footnote" id="{said(name)}">\n{inner}</aside>\n'
                self.where.setdefault(name, self.here)
        if made:
            self.pages.append((self.here, page("Notes", made, self.about.language, "footnotes"), False))

    def make(self, target: Path) -> dict:
        cover = self.front()
        entries: list[Entry] = []
        for number, body in enumerate(self.texts):
            title, first = child(body, "title"), []
            text = words_of_title(title)
            is_book = number == 0 and same(text, self.about.title, self.about.authors)
            self.fresh()
            place = self.here
            made = self.heading(title, 1, ' id="start"') if title is not None and not is_book else ""
            made += self.blocks(body, 1)
            self.add(text, made)
            for one in children(body, "section"):
                first += self.section(one, 1 if is_book or number == 0 or not text else 2)
            is_listed = text and not is_book and any(name == place for name, _, _ in self.pages)
            entries += [Entry(text, f"{place}#start", first)] if is_listed else first
        start = next((name for name, _, _ in self.pages if name.startswith("part")), None)
        if not start:
            raise Unreadable("the FB2 file has no text")
        self.aside()
        pages = [(name, re.sub(r'href="\{to:([^}]*)\}"', lambda found: f'href="{self.where[found[1]]}#{found[1]}"' if found[1] in self.where else 'class="lost"', text), linear) for name, text, linear in self.pages]
        landmarks = [("bodymatter", "Start", start), *([("cover", "Cover", "cover.xhtml")] if cover else [])]
        if not entries:
            entries = [Entry(self.about.title or "Text", start, [])]
        write(target, self.about, pages, entries, self.pictures, cover, landmarks)
        return {"pages": len(pages), "notes": len(self.back), "pictures": len(self.pictures), "contents": len(entries)}


def said_as_is(text: str | None) -> str:
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def words_of_title(title) -> str:
    return " ".join(text for one in children(title, "p") if (text := words(one))) if title is not None else ""


def same(text: str, title: str, authors: list[str]) -> bool:
    def bare(one: str) -> set[str]:
        return set(re.findall(r"\w+", one.lower()))

    return not text or bare(text) <= bare(" ".join([title, *authors])) and bool(bare(title))


def main(source: str, target: str) -> dict:
    try:
        root = parsed(contents(Path(source)))
        if local(root) != "fictionbook":
            raise Unreadable("the file is not an FB2 book")
        return {"done": Book(root).make(Path(target))}
    except Unreadable as exc:
        return {"unreadable": str(exc)}


if __name__ == "__main__":
    print(json.dumps(main(*sys.argv[1:3])), flush=True)
