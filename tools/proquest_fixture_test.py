from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from PIL import Image, ImageDraw
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "proquest_cli.py"
LABELS = ["Cover", "Preface", "i", "1", "2", "Index"]
BOOKS = {
    "2001": {
        "title": "Synthetic Book One",
        "ris": "TY  - BOOK\nTI  - Synthetic Book One\nAU  - Doe, Jane\nAU  - Roe, Richard\nPY  - 2024\nPB  - Example Press\nSN  - 9780000000001\nLA  - English\nER  -\n",
    },
    "2002": {
        "title": "Synthetic Book Two",
        "ris": "TY  - BOOK\nTI  - Synthetic Book Two\nAU  - Example, Alex\nPY  - 2025\nPB  - Fixture House\nSN  - 9780000000002\nLA  - English\nER  -\n",
    },
}


def page_image(index: int) -> bytes:
    image = Image.new("RGB", (900, 1350), (235, 240, 246))
    draw = ImageDraw.Draw(image)
    draw.rectangle((40, 40, 860, 1310), outline=(40, 60, 90), width=6)
    draw.text((90, 100), f"Synthetic fixture page {index + 1}", fill=(20, 30, 50))
    sink = io.BytesIO()
    image.save(sink, format="JPEG", quality=88)
    return sink.getvalue()


class FixtureHandler(BaseHTTPRequestHandler):
    server_version = "ProQuestFixture/1.0"

    def log_message(self, format, *args):
        pass

    def authenticated(self) -> bool:
        return "pq_auth=ok" in (self.headers.get("Cookie") or "")

    def send_body(self, status: int, body: bytes, content_type: str, headers: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def login_page(self):
        html = '<!doctype html><title>Sign in</title><form><input type="text" name="user"><input type="password" name="password"><button>Sign in</button></form>'
        self.send_body(200, html.encode(), "text/html")

    def do_GET(self):
        parsed = urlsplit(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        if path == "/lib/test/home.action":
            if query.get("test_auth") == ["1"]:
                self.send_body(302, b"", "text/html", {"Set-Cookie": "pq_auth=ok; Path=/; HttpOnly; SameSite=Lax", "Location": "/lib/test/home.action"})
                return
            if not self.authenticated():
                self.login_page()
                return
            self.send_body(200, b"<!doctype html><title>Home</title><h1>Ebook Central fixture home</h1>", "text/html")
            return
        if path == "/lib/test/search.action":
            if not self.authenticated():
                self.login_page()
                return
            ids = ["2001", "2002"]
            links = "".join(f'<li class="pub-list-item"><div class="pub-list-item-description"><a href="detail.action?docID={doc_id}">{BOOKS[doc_id]["title"]}</a></div></li>' for doc_id in ids)
            second = '<li class="pub-list-item"><div class="pub-list-item-description"><a href="detail.action?docID=2002">Synthetic Book Two</a></div></li>'
            next_link = (
                '<a id="next-page" aria-label="Next Page" href="#">Next Page</a>'
                "<script>document.getElementById('next-page').addEventListener('click', function (event) {"
                "event.preventDefault(); document.querySelector('ul').innerHTML = " + json.dumps(second) + "; this.remove(); });</script>"
            )
            html = f"<!doctype html><title>Search</title><ul>{links}</ul>{next_link}"
            self.send_body(200, html.encode(), "text/html")
            return
        if path == "/lib/test/biblioExport.action":
            if not self.authenticated():
                self.login_page()
                return
            doc_id = (query.get("docID") or [""])[0]
            book = BOOKS.get(doc_id)
            if not book:
                self.send_body(404, b"", "text/plain")
                return
            self.send_body(200, book["ris"].encode(), "text/plain; charset=utf-8")
            return
        if path == "/lib/test/detail.action":
            if not self.authenticated():
                self.login_page()
                return
            doc_id = (query.get("docID") or [""])[0]
            book = BOOKS.get(doc_id)
            if not book:
                self.send_body(404, b"", "text/plain")
                return
            html = f"<!doctype html><title>{book['title']}</title><h1>{book['title']}</h1><div id='desc-container'>Synthetic abstract.</div>"
            self.send_body(200, html.encode(), "text/html")
            return
        if path == "/lib/test/reader.action":
            if not self.authenticated():
                self.login_page()
                return
            html = f"""<!doctype html><title>Reader fixture</title>
<div class="book-title">Synthetic Book One</div>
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
            self.send_body(200, html.encode(), "text/html")
            return
        if path == "/lib/test/docImage.action":
            if not self.authenticated():
                self.send_body(403, b"", "text/plain")
                return
            encrypted = (query.get("encrypted") or [""])[0]
            number = int(encrypted.rsplit("-", 1)[-1]) if encrypted.rsplit("-", 1)[-1].isdigit() else 1
            self.send_body(200, page_image(number - 1), "image/jpeg")
            return
        self.send_body(404, b"not found", "text/plain")


def run(command: list[str], env: dict) -> dict:
    result = subprocess.run([sys.executable, str(CLI), *command], cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=180)
    if result.returncode != 0:
        raise AssertionError(f"CLI failed ({result.returncode}): {' '.join(command)}\nSTDOUT: {result.stdout}\nSTDERR: {result.stderr}")
    return json.loads(result.stdout)


def main() -> int:
    server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    with tempfile.TemporaryDirectory(prefix="pq-fixture-") as folder:
        root = Path(folder)
        env = dict(os.environ)
        env["SWARMHOLLER_PROQUEST_DATA"] = str(root / "profile")
        login = run(["login", "--start-url", base + "/lib/test/home.action?test_auth=1", "--wait-seconds", "0", "--json"], env)
        assert login["signed_in"] is True
        status = run(["status", "--verify", "--json"], env)
        assert status["signed_in"] is True
        search = run(["search", "--query", "synthetic", "--page", "1", "--limit", "5", "--json"], env)
        assert [row["doc_id"] for row in search["rows"]] == ["2001", "2002"], search
        first = search["rows"][0]
        assert first["authors"] == ["Doe, Jane", "Roe, Richard"], first
        assert first["year"] == 2024 and first["publisher"] == "Example Press", first
        assert search["has_more"] is True
        second_page = run(["search", "--query", "synthetic", "--page", "2", "--limit", "5", "--json"], env)
        assert [row["doc_id"] for row in second_page["rows"]] == ["2002"], second_page
        detail = run(["detail", "--id", "2001", "--json"], env)
        assert detail["row"]["title"] == "Synthetic Book One", detail
        output = root / "capture.pdf"
        download = run(["download", "--id", "2001", "--out", str(output), "--zoom-steps", "4", "--json"], env)
        assert download["pages"] == 6, download
        assert all(size == {"width": 900, "height": 1350} for size in download["image_sizes"]), download
        reader = PdfReader(str(output))
        assert len(reader.pages) == 6, len(reader.pages)
        dimensions = set()
        for page in reader.pages:
            resources = page.get("/Resources").get_object()
            for reference in resources.get("/XObject").get_object().values():
                obj = reference.get_object()
                dimensions.add((obj.get("/Width"), obj.get("/Height")))
        assert dimensions == {(900, 1350)}, dimensions
        print(json.dumps({"result": "PASS", "search_rows": len(search["rows"]), "pdf_pages": len(reader.pages), "image_dimensions": sorted(dimensions), "download": download}, indent=2))
    server.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
