from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import zipfile
import xml.etree.ElementTree as ET
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from PIL import Image, ImageDraw
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from test_proquest_client import LIBRARY, ProQuestSite

SIGN_IN = b'<!doctype html><title>Sign in</title><form><input type="password" name="password"></form>'
LABELS = ["Cover", "Preface", "i", "1", "2", "Index"]


def page_image(index: int) -> bytes:
    image = Image.new("RGB", (900, 1350), (235, 240, 246))
    draw = ImageDraw.Draw(image)
    draw.rectangle((40, 40, 860, 1310), outline=(40, 60, 90), width=6)
    draw.text((90, 100), f"Synthetic fixture page {index + 1}", fill=(20, 30, 50))
    sink = io.BytesIO()
    image.save(sink, format="JPEG", quality=88)
    return sink.getvalue()


class SiteWithPages(ProQuestSite):
    university = "open"

    def page(self, handler):
        url = urlsplit(handler.path)
        path_only = url.path.removeprefix(LIBRARY)
        query = parse_qs(url.query)
        cookies = SimpleCookie(handler.headers.get("Cookie") or "")
        signed = "SESSION" in cookies and cookies["SESSION"].value == self.session and "UNIVERSITY" in cookies and cookies["UNIVERSITY"].value == self.university
        if path_only == "reader.action":
            if not signed:
                handler.send(200, SIGN_IN, "text/html")
                return
            if (query.get("docID") or [""])[0] == "2004":
                port = handler.server.server_address[1]
                epub_html = """<!doctype html><title>EPUB Reader fixture</title>
<style>html,body{margin:0}.epub-container{width:1040px;height:842px;overflow:hidden;background:#fff}iframe{width:1040px;height:842px;border:0;display:block}</style>
<div id="pageInfo"><span class="pageno-status">Page 1 of 3</span><span class="current ga_reader_toolbar_page_location_btn">1</span><span class="endPage"> / 3</span></div>
<button id="prevPage" disabled>Previous</button><button id="nextPage">Next</button>
<div class="epub-container"><iframe id="epubjs-view-fixture"></iframe></div>
<script>
const baseUrl = 'http://127.0.0.1:""" + str(port) + """/lib/example/epubfs/2004/OPS/chapter.xhtml';
const labels = ['EPUB fixture page 1', 'EPUB fixture page 2', 'EPUB fixture page 3'];
let current = 0;
const info = document.querySelector('.current');
const status = document.querySelector('.pageno-status');
const previous = document.getElementById('prevPage');
const next = document.getElementById('nextPage');
const frame = document.getElementById('epubjs-view-fixture');
function render() {
  info.textContent = String(current + 1);
  status.textContent = 'Page ' + (current + 1) + ' of 3';
  previous.disabled = current === 0;
  next.disabled = current === labels.length - 1;
  previous.className = previous.disabled ? 'disabled' : '';
  next.className = next.disabled ? 'disabled' : '';
  frame.srcdoc = '<!doctype html><html xmlns="http://www.w3.org/1999/xhtml"><head><base href="' + baseUrl + '"><title>EPUB Fixture Chapter</title></head><body><h1>' + labels[current] + '</h1></body></html>';
}
previous.addEventListener('click', () => { if (current > 0) { current -= 1; render(); } });
next.addEventListener('click', () => { if (current < labels.length - 1) { current += 1; render(); } });
render();
</script>"""
                handler.send(200, epub_html.encode(), "text/html")
                return
            html = f"""<!doctype html><title>Reader fixture</title>
<div class="book-title">Only for Readers</div>
<button id="tool-viewlarger" aria-label="Zoom In">Zoom In</button>
<span id="tool-current-page-loc">i</span>
<button id="tool-pager-prev">Previous</button>
<button id="tool-pager-next">Next</button>
<div id="pages"></div>
<script>
const labels = {json.dumps(LABELS)};
let current = 2;
let zoomCount = 0;
const label = document.getElementById('tool-current-page-loc');
const previous = document.getElementById('tool-pager-prev');
const next = document.getElementById('tool-pager-next');
const zoom = document.getElementById('tool-viewlarger');
const pages = document.getElementById('pages');
function render() {{
  label.textContent = labels[current];
  previous.disabled = current === 0;
  next.disabled = current === labels.length - 1;
  pages.innerHTML = '';
  const from = Math.max(0, current - 1);
  const to = Math.min(labels.length - 1, current + 1);
  for (let page = from; page <= to; page += 1) {{
    const container = document.createElement('div');
    container.id = 'mainPageContainer_' + (page + 1);
    container.style.width = '900px';
    container.style.height = '1350px';
    const image = document.createElement('img');
    image.src = 'docImage.action?encrypted=page-' + (page + 1);
    image.style.width = '900px';
    image.style.height = '1350px';
    container.appendChild(image);
    pages.appendChild(container);
  }}
}}
previous.addEventListener('click', () => {{ if (previous.disabled) return; if (current > 0) {{ current -= 1; render(); }} }});
next.addEventListener('click', () => {{ if (next.disabled) return; if (current < labels.length - 1) {{ current += 1; render(); }} }});
zoom.addEventListener('click', () => {{ zoomCount += 1; if (zoomCount >= 4) zoom.disabled = true; }});
render();
</script>"""
            handler.send(200, html.encode(), "text/html")
            return
        if path_only == "docImage.action":
            if not signed:
                handler.send(403, b"", "text/plain")
                return
            encrypted = (query.get("encrypted") or [""])[0]
            tail = encrypted.rsplit("-", 1)[-1]
            number = int(tail) if tail.isdigit() else 1
            handler.send(200, page_image(number - 1), "image/jpeg")
            return
        path = handler.path.removeprefix(LIBRARY)
        session = ("Set-Cookie", f"SESSION={self.session}; Path=/; HttpOnly; SameSite=Lax")
        if path == "home.action?test_auth=1":
            handler.send(200, b"<!doctype html><title>Home</title>", "text/html", [session, ("Set-Cookie", f"UNIVERSITY={self.university}; Path=/; HttpOnly; SameSite=Lax")])
        elif "UNIVERSITY" in cookies and cookies["UNIVERSITY"].value == self.university:
            handler.send(200, b"<!doctype html><title>Search</title>", "text/html", [session])
        elif "SESSION" not in cookies:
            handler.send(200, SIGN_IN, "text/html")
        else:
            handler.send(200, b"<!doctype html><title>Search</title>", "text/html")


def run(folder: Path, *command: str, code: int = 0) -> dict:
    env = {**os.environ, "SWARMHOLLER_PROQUEST_DATA": str(folder / "profile")}
    result = subprocess.run([sys.executable, str(ROOT / "proquest_cli.py"), *command, "--json"], env=env, capture_output=True, text=True, encoding="utf-8", timeout=180)
    if result.returncode != code:
        raise AssertionError(f"{command[0]} failed ({result.returncode})\n{result.stdout}\n{result.stderr}")
    return json.loads(result.stdout)


def main() -> int:
    site = SiteWithPages()
    base = f"http://127.0.0.1:{site.server.server_address[1]}{LIBRARY}"
    try:
        with tempfile.TemporaryDirectory(prefix="pq-fixture-") as name:
            folder = Path(name)
            assert run(folder, "login", "--start-url", base + "home.action?test_auth=1", "--wait-seconds", "0")["signed_in"]
            assert run(folder, "status", "--verify")["signed_in"]
            assert [row["access"] for row in run(folder, "search", "--query", "synthetic")["rows"]] == ["download", "read", "download", "read"]
            got = run(folder, "download", "--id", "2001", "--out", str(folder / "book.pdf"))
            assert (folder / "book.pdf").read_bytes() == site.books["2001"]["file"], got
            capture = run(folder, "scrape", "--id", "2002", "--out", str(folder / "capture.pdf"), "--zoom-steps", "4")
            assert capture["pages"] == 6, capture
            assert all(size == {"width": 900, "height": 1350} for size in capture["image_sizes"]), capture
            reader = PdfReader(str(folder / "capture.pdf"))
            assert len(reader.pages) == 6, len(reader.pages)
            dimensions = set()
            for page in reader.pages:
                resources = page.get("/Resources").get_object()
                for reference in resources.get("/XObject").get_object().values():
                    obj = reference.get_object()
                    dimensions.add((obj.get("/Width"), obj.get("/Height")))
            assert dimensions == {(900, 1350)}, dimensions
            epub_capture = run(folder, "scrape", "--id", "2004", "--out", str(folder / "epub.epub"), "--title", "Only for Readers", "--author", "Ada Example; Ben Fixture", "--publisher", "Example Press", "--language", "eng", "--isbn", "9780000000001", "--date", "2024")
            assert epub_capture["extension"] == "epub" and epub_capture["capture_mode"] == "epub-rebuild", epub_capture
            assert epub_capture["pages"] == 1 and epub_capture["reader_total_pages"] == 3, epub_capture
            assert epub_capture["last_label"] == "3" and epub_capture["end_reason"] == "next-disabled", epub_capture
            with zipfile.ZipFile(folder / "epub.epub") as archive:
                names = set(archive.namelist())
                assert {"mimetype", "META-INF/container.xml", "OEBPS/content.opf", "OEBPS/nav.xhtml", "OEBPS/chapter.xhtml"} <= names, names
                assert archive.read("mimetype") == b"application/epub+zip"
                assert archive.testzip() is None
                opf = ET.fromstring(archive.read("OEBPS/content.opf"))
                dc = "{http://purl.org/dc/elements/1.1/}"
                assert opf.find(".//" + dc + "title").text == "Only for Readers"
                assert [node.text for node in opf.findall(".//" + dc + "creator")] == ["Ada Example", "Ben Fixture"]
                assert opf.find(".//" + dc + "publisher").text == "Example Press"
                assert opf.find(".//" + dc + "language").text == "en"
                assert {node.text for node in opf.findall(".//" + dc + "identifier")} >= {"urn:proquest:2004", "9780000000001"}
                for item in opf.findall(".//{http://www.idpf.org/2007/opf}manifest/{http://www.idpf.org/2007/opf}item"):
                    assert "OEBPS/" + item.attrib["href"] in names, item.attrib
                for name in ("OEBPS/nav.xhtml", "OEBPS/chapter.xhtml"):
                    ET.fromstring(archive.read(name))
            site.session = "two"
            run(folder, "search", "--query", "synthetic", code=3)
            assert run(folder, "renew")["signed_in"]
            assert run(folder, "search", "--query", "synthetic")["rows"]
            site.session, site.university = "three", "closed"
            run(folder, "renew", code=3)
            print(json.dumps({"result": "PASS", "size": got["size"]}))
    finally:
        site.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
