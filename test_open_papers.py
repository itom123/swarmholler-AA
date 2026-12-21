import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import open_papers
import sg_tunnel
from open_papers import download, normalize

DOI = "10.21105/joss.00024"


class PaperDownload(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def test_normalize(self):
        self.assertEqual(normalize("https://doi.org/" + DOI.upper()), DOI)
        self.assertEqual(normalize("doi: " + DOI), DOI)
        for bad in ("", "../x", "10.21105/../bad", "10.21105/with spaces"):
            with self.assertRaises(ValueError):
                normalize(bad)

    def test_closed(self):
        def fetch(url, path, *a):
            path.write_text(
                json.dumps(
                    {
                        "doi": DOI,
                        "locations": [
                            {"is_oa": False, "pdf_url": "https://example.org/a"}
                        ],
                    }
                )
            )

        with patch("open_papers._fetch", side_effect=fetch) as fn:
            with self.assertRaisesRegex(ValueError, "No open PDF"):
                download(DOI, self.folder)
            self.assertEqual(fn.call_count, 1)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_reject_html_and_fallback(self):
        sample = b"%PDF-1.4\nstartxref\n200\n%%EOF\n"

        def fetch(url, path, *a):
            if "api.openalex.org" in url:
                path.write_text(
                    json.dumps(
                        {
                            "doi": DOI,
                            "locations": [
                                {"is_oa": True, "pdf_url": "https://example.org/" + p}
                                for p in ["a", "b"]
                            ],
                        }
                    )
                )
            else:
                path.write_bytes(sample if url.endswith("b") else b"<!doctype html>")

        with (
            patch("open_papers._fetch", side_effect=fetch) as fn,
            patch("open_papers.shutil.which", return_value=None),
        ):
            p = download(DOI, self.folder)
            self.assertEqual(p.read_bytes(), sample)
            with self.assertRaises(FileExistsError):
                download(DOI, self.folder)
            self.assertEqual(fn.call_count, 3)

    def test_mismatch(self):
        def fetch(url, path, *a):
            path.write_text(json.dumps({"doi": DOI + "x"}))

        with patch("open_papers._fetch", side_effect=fetch):
            with self.assertRaisesRegex(ValueError, "mismatch"):
                download(DOI, self.folder)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_fetch_tunnel_handles_redirect_and_reports_pdf_bytes(self):
        sample = b"%PDF-1.4\nstartxref\n200\n%%EOF\n"
        calls = []

        def fake_fetch_http(url, path, max_filesize, timeout, host=None):
            calls.append((url, host))
            if url.startswith("https://api.openalex.org/"):
                payload = json.dumps(
                    {
                        "doi": DOI,
                        "locations": [
                            {"is_oa": True, "pdf_url": "https://repo.example/start"}
                        ],
                    }
                ).encode()
                path.write_bytes(payload)
                return {
                    "event": "complete",
                    "status": "200",
                    "redirect_url": "",
                    "size": len(payload),
                }
            if url == "https://repo.example/start":
                path.write_bytes(b"")
                return {
                    "event": "complete",
                    "status": "302",
                    "redirect_url": "https://repo.example/final",
                    "size": 0,
                }
            if url == "https://repo.example/final":
                path.write_bytes(sample)
                return {
                    "event": "complete",
                    "status": "200",
                    "redirect_url": "",
                    "size": len(sample),
                }
            raise AssertionError("unexpected URL " + url)

        expected_meta = (
            "https://api.openalex.org/works/https://doi.org/"
            + DOI
            + "?select=doi,locations"
        )
        with (
            patch.object(sg_tunnel, "enabled", return_value=True),
            patch.object(sg_tunnel, "tunnel_host", return_value="sg-01"),
            patch.object(
                open_papers.sg_tunnel, "fetch_http", side_effect=fake_fetch_http
            ),
            patch("open_papers.shutil.which", return_value=None),
        ):
            saved = open_papers.download(DOI, self.folder, timeout=20)
        self.assertEqual(saved.read_bytes(), sample)
        self.assertEqual(
            calls,
            [
                (expected_meta, "sg-01"),
                ("https://repo.example/start", "sg-01"),
                ("https://repo.example/final", "sg-01"),
            ],
        )


if __name__ == "__main__":
    unittest.main()
