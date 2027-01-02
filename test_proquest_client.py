from __future__ import annotations

import io
import json
import sys
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from proquest_client import ClientError, ProQuestClient, atomic_json, read_json, state_path, storage_path

LIBRARY = "/lib/example/"


def pdf(size: int) -> bytes:
    return b"%PDF-1.6\n" + b"0" * size + b"\n%%EOF\n"


def epub() -> bytes:
    sink = io.BytesIO()
    with zipfile.ZipFile(sink, "w") as book:
        book.writestr("mimetype", "application/epub+zip")
        book.writestr("text.xhtml", "made up " * 200)
    return sink.getvalue()


def book(title, *, free, form="pdf", file=b"", year="2024", download="AVAILABLE"):
    return {"title": title, "free": free, "form": form, "file": file, "year": year, "download": download}


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


class ProQuestSite:
    def __init__(self):
        self.books = {
            "2001": book("A Synthetic Book : Notes", free=True, file=pdf(700_000)),
            "2002": book("Only for Readers", free=False),
            "2003": book("A Flowing Book", free=True, form="epub", file=epub()),
            "2004": book("Closed", free=False, download="UNAVAILABLE", year=""),
        }
        self.asked = []
        self.session = "one"
        self.answer = None
        self.declares = False
        self.hold = None
        site = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def send(self, status, body, kind="application/json", headers=()):
                raw = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(raw)))
                for name, value in headers:
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(raw)

            def reply(self, body=None):
                url = urlsplit(self.path)
                if not url.path.startswith(LIBRARY + "api/"):
                    return site.page(self)
                site.asked.append((self.command, url.path.removeprefix(LIBRARY), body, self.headers.get("Accept")))
                if site.answer:
                    return self.send(*site.answer)
                if f"SESSION={site.session}" not in (self.headers.get("Cookie") or ""):
                    return self.send(200, {"title": None, "error": "UNAUTHORIZED", "redirect": "/auth/login.action"})
                return site.route(self, url.path.removeprefix(LIBRARY + "api/").split("/"), {name: values[0] for name, values in parse_qs(url.query).items()}, body)

            def do_GET(self):
                self.reply()

            def do_POST(self):
                self.reply(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))

        self.server = QuietServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def sign_in(self, root: Path, session="one"):
        self.session = session
        atomic_json(state_path(root), {"library": "example", "base_url": f"http://127.0.0.1:{self.server.server_address[1]}{LIBRARY}"})
        atomic_json(storage_path(root), {
            "cookies": [
                {"name": "SESSION", "value": session, "domain": "127.0.0.1", "path": "/", "expires": -1, "httpOnly": True, "secure": False, "sameSite": "Lax"},
                {"name": "OTHER", "value": "kept", "domain": ".example.org", "path": "/", "expires": -1, "httpOnly": False, "secure": True, "sameSite": "None"},
            ],
            "origins": [{"origin": "https://example.org", "localStorage": []}],
        })

    def page(self, handler):
        handler.send(404, b"", "text/plain")

    def route(self, handler, place, query, body):
        if place == ["session"]:
            return handler.send(200, {"userID": 7}, headers=[("Set-Cookie", "BALANCE=b2; Path=/")])
        if place == ["search"]:
            assert body["bookStatusFilter"] == "ownedAndSub", body
            found = [(key, item) for key, item in self.books.items() if item["free"] or "unLimitedPrintCopyDownloadFilter" not in body]
            first = (body["pageNo"] - 1) * body["pageSize"]
            shown = found[first:first + body["pageSize"]] if body["query"] != "nothing" else []
            if not shown:
                return handler.send(200, {"searchResults": None, "invalidSearch": False})
            return handler.send(200, {"searchResults": {
                "pagination": {"pageNo": body["pageNo"], "pageSize": body["pageSize"], "totalSize": len(found), "lastPage": -(-len(found) // body["pageSize"])},
                "items": [self.item(key, item) for key, item in shown],
            }})
        key, item = place[2], self.books[place[2]]
        if place[3:] == ["status"]:
            if item["download"] != "AVAILABLE":
                return handler.send(200, {"status": "NO_ACCESS", "accessDetail": None, "docMeta": None})
            return handler.send(200, {"status": "SUCCESS", "accessDetail": {"drmFree": item["free"]}, "docMeta": {"pages": 12, "fileSize": len(item["file"]) + 500, "fullTitle": item["title"], "formats": [item["form"].upper()], "contributors": ["Example, Ada"]}})
        if place[3:] == ["submit"]:
            return handler.send(200, {"status": "SUCCESS" if item["free"] and body["drmFree"] is True and body["format"] == item["form"] else "NO_ACCESS"})
        if handler.headers.get("Accept") == "application/json":
            return handler.send(406, b"")
        assert query["format"] == item["form"] and query["drmFree"] == "true", query
        handler.send_response(200)
        handler.send_header("Content-Type", "application/octet-stream")
        if self.declares:
            handler.send_header("Content-Length", str(self.declares))
            handler.send_header("Connection", "close")
            handler.end_headers()
            handler.wfile.write(item["file"])
            handler.close_connection = True
            return None
        handler.send_header("Transfer-Encoding", "chunked")
        handler.end_headers()
        for at in range(0, len(item["file"]), 100_000):
            if self.hold and at:
                self.hold.wait(10)
            part = item["file"][at:at + 100_000]
            handler.wfile.write(b"%x\r\n" % len(part) + part + b"\r\n")
        handler.wfile.write(b"0\r\n\r\n")
        return None

    def item(self, key, item):
        return {
            "docId": int(key),
            "metaData": {
                "fullTitle": item["title"], "printPublicationYear": item["year"], "language": "eng", "publisher": "Example Press", "eIsbn": "9780000000001",
                "fileSize": str(len(item["file"]) + 500), "format": {"0": {"pdf": "PDF", "epub": "epub"}[item["form"]]},
                "contributors": {"0": {"name": "Example, Ada", "role": "Author"}, "1": {"name": "Fixture, Ben", "role": "Editor"}},
            },
            "docAttributes": {"readStatus": "AVAILABLE", "drmFree": item["free"], "downloadStatus": item["download"]},
        }


class SignedInTestCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.data = self.root / "login"
        self.site = ProQuestSite()
        self.addCleanup(self.site.close)
        self.site.sign_in(self.data)


class ProQuestClientTests(SignedInTestCase):
    def refused(self, code, call, *args, **more):
        with self.assertRaises(ClientError) as caught:
            call(*args, **more)
        self.assertEqual(caught.exception.code, code)

    def test_a_search_says_of_each_book_if_it_can_be_downloaded(self):
        found = ProQuestClient(self.data).search("synthetic")
        self.assertEqual([(row["doc_id"], row["access"], row["format"]) for row in found["rows"]], [("2001", "download", "pdf"), ("2002", "read", "pdf"), ("2003", "download", "epub"), ("2004", "read", "pdf")])
        self.assertFalse(found["has_more"])
        first = found["rows"][0]
        self.assertEqual((first["authors"], first["year"], first["size"], first["isbns"]), (["Example, Ada", "Fixture, Ben"], 2024, len(self.site.books["2001"]["file"]) + 500, ["9780000000001"]))
        self.assertTrue(first["reader_url"].endswith("/lib/example/reader.action?docID=2001"))
        self.assertIsNone(found["rows"][3]["year"])

    def test_only_books_to_download_and_pages(self):
        site = ProQuestClient(self.data)
        self.assertEqual([row["doc_id"] for row in site.search("synthetic", downloadable=True)["rows"]], ["2001", "2003"])
        self.assertTrue(site.search("synthetic", 1, 3)["has_more"])
        self.assertEqual([row["doc_id"] for row in site.search("synthetic", 2, 3)["rows"]], ["2004"])
        self.assertEqual(site.search("nothing"), {"rows": [], "has_more": False})

    def test_a_download_tells_its_true_progress_and_is_whole(self):
        for doc_id, form in (("2001", "pdf"), ("2003", "epub")):
            seen = []
            got = ProQuestClient(self.data).download(doc_id, self.root / "got" / doc_id, progress=lambda done, total: seen.append((done, total)))
            file = self.site.books[doc_id]["file"]
            self.assertEqual(Path(got["path"]).read_bytes(), file)
            self.assertEqual((got["extension"], got["size"], got["pages"]), (form, len(file), 12))
            self.assertEqual(seen[-1], (len(file), len(file) + 500))
            self.assertEqual([done for done, _ in seen], sorted({done for done, _ in seen}))

    def test_a_book_for_reading_is_never_fetched(self):
        for doc_id in ("2002", "2004"):
            self.refused("read_only", ProQuestClient(self.data).download, doc_id, self.root / "got")
        self.assertFalse((self.root / "got").exists())
        self.assertEqual({path.rsplit("/", 1)[-1] for _, path, _, _ in self.site.asked}, {"status"})

    def test_a_broken_or_false_file_is_refused(self):
        self.site.declares = len(self.site.books["2001"]["file"]) + 9
        self.refused("network", ProQuestClient(self.data).download, "2001", self.root / "got")
        self.site.declares = False
        self.site.books["2001"]["file"] = b"<html>Sorry</html>"
        self.refused("verification_failed", ProQuestClient(self.data).download, "2001", self.root / "got")
        self.site.books["2001"]["file"] = pdf(700_000)[:-20]
        self.refused("verification_failed", ProQuestClient(self.data).download, "2001", self.root / "got")

    def test_a_download_stops_on_request_and_at_its_limits(self):
        download = ProQuestClient(self.data).download
        self.refused("cancelled", download, "2001", self.root / "got", should_stop=lambda: True)
        self.refused("timeout", download, "2001", self.root / "got", max_seconds=-1)
        self.refused("too_large", download, "2001", self.root / "got", max_bytes=1000)

    def test_a_lost_login_is_told_apart_from_a_fault(self):
        self.assertTrue(ProQuestClient(self.data).signed_in())
        self.site.session = "two"
        self.assertFalse(ProQuestClient(self.data).signed_in())
        self.refused("signed_out", ProQuestClient(self.data).search, "synthetic")
        for answer, code in (((500, b""), "upstream"), ((401, b""), "signed_out"), ((429, b""), "rate_limited"), ((200, b"<html>"), "bad_output"), ((200, {"error": "OTHER"}), "upstream"), ((200, []), "bad_output")):
            self.site.answer = answer
            self.refused(code, ProQuestClient(self.data).search, "synthetic")
        self.refused("signed_out", ProQuestClient, self.root / "nobody")
        self.site.close()
        self.refused("network", ProQuestClient(self.data).search, "synthetic")

    def test_the_login_stays_fresh_and_a_newer_login_is_kept(self):
        site = ProQuestClient(self.data)
        site.signed_in()
        kept = read_json(storage_path(self.data))
        self.assertEqual({cookie["name"]: cookie["value"] for cookie in kept["cookies"]}, {"SESSION": "one", "OTHER": "kept", "BALANCE": "b2"})
        self.assertEqual(kept["origins"][0]["origin"], "https://example.org")
        older = ProQuestClient(self.data)
        older._known = {}
        self.site.sign_in(self.data, "three")
        older.save()
        self.assertEqual(read_json(storage_path(self.data))["cookies"][0]["value"], "three")


if __name__ == "__main__":
    unittest.main()
