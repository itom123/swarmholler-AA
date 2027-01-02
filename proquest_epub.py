from __future__ import annotations

import hashlib
import html
import posixpath
import re
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree

MEDIA = {
    ".xhtml": "application/xhtml+xml",
    ".html": "application/xhtml+xml",
    ".htm": "application/xhtml+xml",
    ".css": "text/css",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".js": "application/javascript",
    ".mp3": "audio/mpeg",
    ".mp4": "video/mp4",
    ".m4a": "audio/mp4",
    ".wav": "audio/wav",
}
CONTAINER = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""


def safe_rel(value: str) -> str:
    path = posixpath.normpath(str(value or "").replace("\\", "/")).lstrip("/")
    if not path or path == "." or path.startswith("../") or "/../" in "/" + path:
        raise ValueError("Unsafe EPUB member path")
    return path


def media_type(path: str) -> str:
    return MEDIA.get(Path(path).suffix.lower(), "application/octet-stream")


def esc(value: object) -> str:
    return html.escape(str(value or ""), quote=True)


def build_epub(output: Path, *, doc_id: str, title: str, authors: list[str], language: str, chapters: list[dict], resources: dict[str, bytes], metadata: dict[str, str] | None = None) -> dict:
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    author_list = [str(name).strip() for name in authors if str(name or "").strip()]
    lang = re.sub(r"[^A-Za-z0-9-]", "", str(language or "en")).replace("_", "-") or "en"
    lang = {"eng": "en", "fre": "fr", "fra": "fr", "ger": "de", "deu": "de", "spa": "es", "ita": "it", "por": "pt", "rus": "ru", "jpn": "ja", "kor": "ko", "chi": "zh", "zho": "zh"}.get(lang.lower(), lang)
    book_title = str(title or f"ProQuest {doc_id}").strip() or f"ProQuest {doc_id}"
    meta = dict(metadata or {})
    manifest: list[tuple[str, str, str, str]] = []
    used_paths: set[str] = set()
    used_ids: set[str] = set()

    def member_id(prefix: str, rel: str) -> str:
        base = re.sub(r"[^A-Za-z0-9_.-]+", "-", rel).strip("-.") or "item"
        candidate = f"{prefix}-{base}"[:100]
        number = 2
        while candidate in used_ids:
            candidate = f"{prefix}-{base[:90]}-{number}"
            number += 1
        used_ids.add(candidate)
        return candidate

    nav = ['<?xml version="1.0" encoding="UTF-8"?>', f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{esc(lang)}" lang="{esc(lang)}"><head><title>Contents</title></head><body><nav epub:type="toc" id="toc"><h1>Contents</h1><ol>']
    spine: list[str] = []
    chapter_members: list[tuple[str, str]] = []
    chapter_files: dict[str, str] = {}
    for index, chapter in enumerate(chapters, 1):
        rel = safe_rel(str(chapter["path"]))
        if rel in used_paths:
            continue
        raw_html = str(chapter.get("html") or "")
        try:
            ElementTree.fromstring(raw_html)
        except ElementTree.ParseError as exc:
            raise ValueError(f"Chapter {rel} is not well-formed XHTML: {exc}") from exc
        used_paths.add(rel)
        item_id = member_id("chap", rel)
        manifest.append((item_id, rel, media_type(rel), ""))
        spine.append(item_id)
        chapter_files[rel] = raw_html
        chapter_title = str(chapter.get("title") or f"Section {index}").strip() or f"Section {index}"
        href = esc(rel)
        nav.append(f'<li><a href="{href}">{esc(chapter_title)}</a></li>')
        chapter_members.append((rel, item_id))
    if not spine:
        raise ValueError("The EPUB has no chapters")
    for rel, data in sorted(resources.items()):
        rel = safe_rel(rel)
        if not rel or rel == "nav.xhtml" or rel == "content.opf" or rel in used_paths:
            continue
        used_paths.add(rel)
        if not isinstance(data, (bytes, bytearray)):
            continue
        manifest.append((member_id("res", rel), rel, media_type(rel), ""))
    nav.append("</ol></nav></body></html>")
    nav_text = "\n".join(nav) + "\n"
    try:
        ElementTree.fromstring(nav_text)
    except ElementTree.ParseError as exc:
        raise ValueError(f"The generated navigation is not well-formed XHTML: {exc}") from exc
    modified = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    metadata_rows = [
        f'<dc:identifier id="pub-id">urn:proquest:{esc(doc_id)}</dc:identifier>',
        f"<dc:title>{esc(book_title)}</dc:title>",
        f"<dc:language>{esc(lang)}</dc:language>",
    ]
    for name in author_list:
        metadata_rows.append(f"<dc:creator>{esc(name)}</dc:creator>")
    for key, tag in (("publisher", "dc:publisher"), ("date", "dc:date"), ("rights", "dc:rights"), ("description", "dc:description")):
        value = str(meta.get(key) or "").strip()
        if value:
            metadata_rows.append(f"<{tag}>{esc(value)}</{tag}>")
    if meta.get("isbn"):
        metadata_rows.append(f'<dc:identifier id="isbn" opf:scheme="ISBN">{esc(meta["isbn"])}</dc:identifier>')
    metadata_rows.append(f'<meta property="dcterms:modified">{modified}</meta>')
    opf = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<package xmlns="http://www.idpf.org/2007/opf" xmlns:opf="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="pub-id" xml:lang="{esc(lang)}">',
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">',
        *metadata_rows,
        "</metadata>",
        "<manifest>",
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        *[f'<item id="{esc(item_id)}" href="{esc(href)}" media-type="{esc(kind)}"{(" properties=" + esc(props)) if props else ""}/>' for item_id, href, kind, props in manifest],
        "</manifest>",
        "<spine>",
        *[f'<itemref idref="{esc(item_id)}"/>' for item_id in spine],
        "</spine>",
        "</package>",
        "",
    ]
    opf_text = "\n".join(opf)
    try:
        ElementTree.fromstring(opf_text)
    except ElementTree.ParseError as exc:
        raise ValueError(f"The generated package document is not well-formed XML: {exc}") from exc
    with zipfile.ZipFile(output, "w") as book:
        book.writestr("mimetype", b"application/epub+zip", compress_type=zipfile.ZIP_STORED)
        book.writestr("META-INF/container.xml", CONTAINER.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        book.writestr("OEBPS/content.opf", opf_text.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        book.writestr("OEBPS/nav.xhtml", nav_text.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        for rel, text in chapter_files.items():
            if rel not in resources:
                book.writestr("OEBPS/" + rel, text.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        for rel, data in sorted(resources.items()):
            rel = safe_rel(rel)
            if rel and rel not in {"nav.xhtml", "content.opf"} and isinstance(data, (bytes, bytearray)):
                book.writestr("OEBPS/" + rel, bytes(data), compress_type=zipfile.ZIP_DEFLATED)
    raw = output.read_bytes()
    return {
        "extension": "epub",
        "pages": len(spine),
        "chapters": len(spine),
        "resources": len(resources),
        "bytes": len(raw),
        "size": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "md5": hashlib.md5(raw).hexdigest(),
        "mimetype": "application/epub+zip",
        "modified": modified,
    }
