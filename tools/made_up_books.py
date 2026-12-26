from __future__ import annotations

import io
import struct
import zipfile
import zlib
from html import escape
from typing import NamedTuple

XHTML = 'xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"'
KINDS = {"xhtml": "application/xhtml+xml", "png": "image/png", "svg": "image/svg+xml", "css": "text/css", "otf": "font/otf", "js": "text/javascript"}


class Line(NamedTuple):
    title: str
    address: str
    below: tuple[Line, ...] = ()


def png(width: int, height: int, colour: tuple[int, int, int] = (40, 90, 140)) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    rows = (b"\0" + bytes(colour) * width) * height
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def page(body: str, title: str = "", head: str = "", attributes: str = "") -> str:
    return f'<html {XHTML}{attributes and " " + attributes}><head><title>{escape(title)}</title>{head}</head><body>{body}</body></html>'


def _rows(lines: tuple[Line, ...] | list[Line]) -> str:
    return "<ol>" + "".join(f'<li><a href="{line.address}">{escape(line.title)}</a>{_rows(line.below) if line.below else ""}</li>' for line in lines) + "</ol>"


def _points(lines: tuple[Line, ...] | list[Line]) -> str:
    return "".join(f'<navPoint><navLabel><text>{escape(line.title)}</text></navLabel><content src="{line.address}"/>{_points(line.below)}</navPoint>' for line in lines)


def epub(
    files: dict[str, str | bytes], contents: list[Line] | None = None, title: str = "A Made-up Book", author: str = "A. Writer", language: str = "en",
    metas: str = "", direction: str = "", cover: str = "", aside: tuple[str, ...] = (), old_contents: bool = False, extra: dict[str, str | bytes] | None = None,
    packing: int = zipfile.ZIP_DEFLATED,
) -> bytes:
    pages = [name for name in files if name.endswith(".xhtml")]
    contents = contents if contents is not None else [Line(f"Chapter {n}", name) for n, name in enumerate(pages, 1)]
    listed = "".join(
        f'<item id="i{n}" href="{name}" media-type="{KINDS[name.rpartition(".")[2]]}"{" properties=" + chr(34) + "cover-image" + chr(34) if name == cover else ""}/>'
        for n, name in enumerate(files))
    numbers = {name: n for n, name in enumerate(files)}
    order = "".join(f'<itemref idref="i{numbers[name]}"{" linear=" + chr(34) + "no" + chr(34) if name in aside else ""}/>' for name in pages)
    if old_contents:
        listed += '<item id="toc" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
        map_of = f'<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><navMap>{_points(contents)}</navMap></ncx>'
    else:
        listed += '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
        map_of = page(f'<nav epub:type="toc">{_rows(contents)}</nav>', "Contents")
    parts = {
        "META-INF/container.xml": '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OPS/book.opf" media-type="application/oebps-package+xml"/></rootfiles></container>',
        "OPS/book.opf": (
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f'<dc:identifier id="id">urn:uuid:12345678-1234-4234-8234-123456789abc</dc:identifier><dc:title>{escape(title)}</dc:title><dc:creator>{escape(author)}</dc:creator>'
            f'<dc:language>{language}</dc:language>{metas}</metadata><manifest>{listed}</manifest>'
            f'<spine{" toc=" + chr(34) + "toc" + chr(34) if old_contents else ""}{" page-progression-direction=" + chr(34) + direction + chr(34) if direction else ""}>{order}</spine></package>'),
        "OPS/toc.ncx" if old_contents else "OPS/nav.xhtml": map_of,
        **{f"OPS/{name}": data for name, data in files.items()},
        **(extra or {}),
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", packing) as book:
        book.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")
        for name, data in parts.items():
            book.writestr(name, data)
    return out.getvalue()
