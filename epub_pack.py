from __future__ import annotations

import hashlib
import html
import re
import uuid
import zipfile
from pathlib import Path
from typing import Iterable, NamedTuple

XHTML = "http://www.w3.org/1999/xhtml"
OPS = "http://www.idpf.org/2007/ops"
MADE_AT = "2000-01-01T00:00:00Z"
KINDS = {".xhtml": "application/xhtml+xml", ".css": "text/css", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif", ".svg": "image/svg+xml", ".webp": "image/webp"}
PACKED = (".jpg", ".jpeg", ".png", ".gif", ".webp")
STYLE = """html { hyphens: auto; }
body { margin: 0 5%; line-height: 1.4; }
p { margin: 0; text-indent: 1.3em; text-align: justify; widows: 2; orphans: 2; }
h1, h2, h3, h4, h5, h6 { text-align: center; text-indent: 0; font-weight: normal; line-height: 1.25; hyphens: none; break-after: avoid; }
h1 { margin: 3em 0 1.6em; font-size: 1.6em; }
h2 { margin: 2.4em 0 1.2em; font-size: 1.35em; }
h3, h4, h5, h6 { margin: 1.8em 0 0.8em; font-size: 1.1em; font-style: italic; }
h1 + p, h2 + p, h3 + p, h4 + p, h5 + p, h6 + p, hr + p, p.gap, .epigraph p, .cite p, .stanza p, .author, .titlepage p { text-indent: 0; }
p.gap { margin-top: 1.4em; }
hr { width: 20%; margin: 1.6em auto; border: 0; border-top: 1px solid; }
.epigraph { margin: 1em 0 1.6em 30%; font-size: 0.92em; }
blockquote.cite { margin: 1em 2em; font-size: 0.95em; }
.poem { margin: 1em 0 1em 2em; }
.stanza { margin: 0 0 1em; break-inside: avoid; }
.stanza p { padding-left: 1.5em; text-indent: -1.5em; text-align: left; }
.author { margin-top: 0.4em; text-align: right; font-variant: small-caps; }
figure { margin: 1.4em 0; text-align: center; break-inside: avoid; }
img { max-width: 100%; max-height: 95vh; }
table { margin: 1em auto; border-collapse: collapse; }
td, th { padding: 0.25em 0.6em; vertical-align: top; }
sup, sub { font-size: 0.7em; line-height: 0; }
.titlepage { text-align: center; }
.titlepage p { text-align: center; margin: 0.6em 0; }
.cover { margin: 0; padding: 0; text-align: center; }
aside { margin: 0 0 0.8em; font-size: 0.92em; }
"""


class Entry(NamedTuple):
    title: str
    address: str
    entries: list


class About(NamedTuple):
    title: str
    authors: list[str]
    language: str = ""
    translators: Iterable[str] = ()
    publisher: str = ""
    year: str = ""
    isbn: str = ""
    description: str = ""
    subjects: Iterable[str] = ()
    series: str = ""
    volume: str = ""


def said(text: str) -> str:
    return html.escape(re.sub(r"\s+", " ", text).strip(), quote=True)


def page(title: str, body: str, language: str = "", kind: str = "", name: str = "") -> str:
    tongue = f' lang="{said(language)}" xml:lang="{said(language)}"' if language else ""
    marks = (f' epub:type="{kind}"' if kind else "") + (f' class="{name}"' if name else "")
    return (
        f'<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n<html xmlns="{XHTML}" xmlns:epub="{OPS}"{tongue}>\n<head><title>{said(title) or "&#160;"}</title>'
        f'<link rel="stylesheet" type="text/css" href="style.css"/></head>\n<body{marks}>\n{body}\n</body>\n</html>\n')


def listed(entries: list[Entry]) -> str:
    return "<ol>" + "".join(f'<li><a href="{said(entry.address)}">{said(entry.title)}</a>{listed(entry.entries) if entry.entries else ""}</li>' for entry in entries) + "</ol>" if entries else ""


def nav(entries: list[Entry], language: str = "", landmarks: Iterable[tuple[str, str, str]] = ()) -> str:
    places = "".join(f'<li><a epub:type="{kind}" href="{said(address)}">{said(title)}</a></li>' for kind, title, address in landmarks)
    return page("Contents", f'<nav epub:type="toc" id="toc">{listed(entries)}</nav>' + (f'<nav epub:type="landmarks" hidden="hidden"><ol>{places}</ol></nav>' if places else ""), language).replace('<link rel="stylesheet" type="text/css" href="style.css"/>', "")


def ncx(entries: list[Entry], title: str, identity: str) -> str:
    count = 0

    def points(some: list[Entry]) -> str:
        nonlocal count
        made = ""
        for entry in some:
            count += 1
            made += f'<navPoint id="n{count}" playOrder="{count}"><navLabel><text>{said(entry.title)}</text></navLabel><content src="{said(entry.address)}"/>'
            made += points(entry.entries) + "</navPoint>"
        return made

    inner = points(entries)
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
        f'<head><meta name="dtb:uid" content="{said(identity)}"/></head><docTitle><text>{said(title)}</text></docTitle><navMap>{inner}</navMap></ncx>\n')


def metadata(about: About, identity: str) -> str:
    rows = [f'<dc:identifier id="id">{said(identity)}</dc:identifier>', f'<dc:title id="title">{said(about.title)}</dc:title>', f"<dc:language>{said(about.language or 'und')}</dc:language>"]
    if about.isbn:
        rows.append(f"<dc:identifier>urn:isbn:{said(about.isbn)}</dc:identifier>")
    for role, names in (("aut", about.authors), ("trl", about.translators)):
        for number, name in enumerate(names):
            tag = "creator" if role == "aut" else "contributor"
            rows += [f'<dc:{tag} id="{role}{number}">{said(name)}</dc:{tag}>', f'<meta refines="#{role}{number}" property="role" scheme="marc:relators">{role}</meta>']
    for tag, value in (("publisher", about.publisher), ("date", about.year), ("description", about.description)):
        if value:
            rows.append(f"<dc:{tag}>{said(value)}</dc:{tag}>")
    rows += [f"<dc:subject>{said(one)}</dc:subject>" for one in about.subjects if one.strip()]
    if about.series:
        rows.append(f'<meta property="belongs-to-collection" id="series">{said(about.series)}</meta><meta refines="#series" property="collection-type">series</meta>')
        if about.volume:
            rows.append(f'<meta refines="#series" property="group-position">{said(about.volume)}</meta>')
    rows.append(f'<meta property="dcterms:modified">{MADE_AT}</meta>')
    return "".join(rows)


def identity_of(parts: Iterable[bytes]) -> str:
    total = hashlib.sha256()
    for part in parts:
        total.update(part)
    return f"urn:uuid:{uuid.UUID(bytes=total.digest()[:16], version=4)}"


def pack(target: Path, files: Iterable[tuple[str, bytes]]) -> None:
    with zipfile.ZipFile(target, "w") as book:
        for name, data in (("mimetype", b"application/epub+zip"), *files):
            entry = zipfile.ZipInfo(name)
            entry.compress_type = zipfile.ZIP_STORED if name == "mimetype" or Path(name).suffix.lower() in PACKED else zipfile.ZIP_DEFLATED
            book.writestr(entry, data)


def write(target: Path, about: About, pages: list[tuple[str, str, bool]], entries: list[Entry], pictures: dict[str, bytes], cover: str = "", landmarks: Iterable[tuple[str, str, str]] = ()) -> None:
    identity = identity_of(text.encode("utf-8") for _, text, _ in pages)
    files = [("style.css", STYLE.encode()), ("toc.ncx", ncx(entries, about.title, identity).encode()), ("nav.xhtml", nav(entries, about.language, landmarks).encode())]
    files += [(name, text.encode("utf-8")) for name, text, _ in pages]
    items = ['<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>', '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>', '<item id="style" href="style.css" media-type="text/css"/>']
    items += [f'<item id="p{number}" href="{said(name)}" media-type="application/xhtml+xml"/>' for number, (name, _, _) in enumerate(pages)]
    for number, (name, data) in enumerate(pictures.items()):
        files.append((name, data))
        mark = ' properties="cover-image"' if name == cover else ""
        items.append(f'<item id="i{number}" href="{said(name)}" media-type="{KINDS[Path(name).suffix.lower()]}"{mark}/>')
    named = f'<meta name="cover" content="i{list(pictures).index(cover)}"/>' if cover else ""
    spine = "".join(f'<itemref idref="p{number}"{"" if linear else " linear=" + chr(34) + "no" + chr(34)}/>' for number, (_, _, linear) in enumerate(pages))
    package = (
        '<?xml version="1.0" encoding="utf-8"?>\n<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
        f'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">{metadata(about, identity)}{named}</metadata>\n<manifest>{"".join(items)}</manifest>\n<spine toc="ncx">{spine}</spine></package>\n')
    box = (
        '<?xml version="1.0"?>\n<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
        '<rootfile full-path="book/package.opf" media-type="application/oebps-package+xml"/></rootfiles></container>\n')
    pack(target, [("META-INF/container.xml", box.encode()), ("book/package.opf", package.encode("utf-8")), *((f"book/{name}", data) for name, data in files)])
