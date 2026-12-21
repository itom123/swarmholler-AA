import io
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import ziprange


class ZipRangeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("10.1234_other.pdf", b"other" * 500)
            self.pdf = b"%PDF-1.7\n" + (b"selected paper bytes\n" * 1000)
            archive.writestr("10.1234_abc.def.pdf", self.pdf)
            archive.writestr("notes.txt", b"not a paper")
        self.zip_bytes = buffer.getvalue()
        self.manifest = self.root / "manifest.torrent"
        self.manifest.write_bytes(b"placeholder")
        self.cache = self.root / "zip_cache.db"
        self.calls = []
        self.enterContext(patch.dict(os.environ, {"SWARMHOLLER_ZIP_CACHE": str(self.cache)}))

    def fake_fetch(self, manifest, index, offset, length, output, timeout, **kwargs):
        self.calls.append((offset, length))
        output.write_bytes(self.zip_bytes[offset : offset + length])

    def test_directory_cache_selection_and_member_fetch(self):
        self.calls = []
        entries = ziprange.directory(
            self.manifest, 2, len(self.zip_bytes), "a" * 40, 20, fetch=self.fake_fetch
        )
        self.assertEqual([entry["name"] for entry in entries][:2], ["10.1234_other.pdf", "10.1234_abc.def.pdf"])
        first_calls = len(self.calls)
        cached = ziprange.directory(
            self.manifest, 2, len(self.zip_bytes), "a" * 40, 20, fetch=self.fake_fetch
        )
        self.assertEqual(entries, cached)
        self.assertEqual(len(self.calls), first_calls)
        picks = ziprange.candidate_members(entries, "10.1234/abc.def", expected_size=len(self.pdf))
        self.assertEqual(picks[0]["name"], "10.1234_abc.def.pdf")
        data, crc = ziprange.fetch_member(
            self.manifest, 2, len(self.zip_bytes), picks[0], self.root / "work", 20, fetch=self.fake_fetch
        )
        self.assertEqual(data, self.pdf)
        self.assertEqual(crc, picks[0]["crc"])

    def test_large_central_directory_fetches_missing_prefix(self):
        calls = []

        def tail_only(manifest, index, offset, length, output, timeout, **kwargs):
            calls.append((offset, length))
            output.write_bytes(self.zip_bytes[offset : offset + length])

        old_tail = ziprange.TAIL_BYTES
        ziprange.TAIL_BYTES = 40
        try:
            entries = ziprange.directory(
                self.manifest, 2, len(self.zip_bytes), "b" * 40, 20, fetch=tail_only
            )
            self.assertEqual(len(entries), 3)
            self.assertGreaterEqual(len(calls), 2)
        finally:
            ziprange.TAIL_BYTES = old_tail

    def test_bad_crc_rejected(self):
        entries = ziprange.directory(
            self.manifest, 2, len(self.zip_bytes), "c" * 40, 20, fetch=self.fake_fetch
        )
        entry = next(e for e in entries if e["name"] == "10.1234_abc.def.pdf")
        entry = dict(entry, crc=entry["crc"] ^ 0xFFFFFFFF)
        with self.assertRaises(ziprange.ZipRangeError):
            ziprange.fetch_member(
                self.manifest, 2, len(self.zip_bytes), entry, self.root / "work", 20, fetch=self.fake_fetch
            )


if __name__ == "__main__":
    unittest.main()
