import hashlib
import io
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import scimag_fetch


class ScimagRangeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "out"
        self.pdf = b"%PDF-1.7\n" + (b"paper body\n" * 1200)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("10.5555_other.pdf", b"other" * 1000)
            archive.writestr("10.5555_range.test.pdf", self.pdf)
        self.zip_bytes = buf.getvalue()
        self.digest = hashlib.md5(self.pdf).hexdigest()
        self.manifest = self.root / "sm.torrent"
        self.manifest.write_bytes(b"manifest")
        self.cache = self.root / "zip_cache.db"
        self.calls = []

    def fake_range(self, manifest, index, offset, length, output, timeout, host=None, stall_seconds=None):
        self.calls.append((offset, length))
        output.write_bytes(self.zip_bytes[offset : offset + length])

    def test_download_uses_only_range_fetches_and_caches_directory(self):
        hit = {
            "md5": self.digest,
            "zip_name": "libgen.scimag00000000-00000999.zip",
            "name": "sm_00000000-00009999.torrent",
            "filesize": len(self.pdf),
        }
        with (
            patch.dict(os.environ, {"SWARMHOLLER_ZIP_CACHE": str(self.cache), "SWARMHOLLER_RANGE_FETCH": "1"}),
            patch.object(scimag_fetch.scimag, "lookup", return_value=[hit]),
            patch.object(scimag_fetch.scimag, "ROOT", self.root),
            patch.object(scimag_fetch, "_manifest", return_value=(self.manifest, "a" * 40)),
            patch.object(scimag_fetch, "select", return_value=(2, len(self.zip_bytes))),
            patch.object(scimag_fetch.sg_tunnel, "enabled", return_value=True),
            patch.object(scimag_fetch.sg_tunnel, "fetch_torrent_range", side_effect=self.fake_range),
            patch.object(scimag_fetch.retrieval, "transfer", side_effect=AssertionError("whole archive must not be fetched")),
        ):
            saved = scimag_fetch.download("10.5555/range.test", self.out, timeout=30)
        self.assertEqual(saved.read_bytes(), self.pdf)
        self.assertGreaterEqual(len(self.calls), 2)
        self.assertTrue(self.cache.is_file())
        self.assertEqual(list(self.out.glob("*.pdf")), [saved])

    def test_download_prefers_byteoffset_range_when_mapped(self):
        hit = {
            "md5": self.digest,
            "zip_name": "libgen.scimag00000000-00000999.zip",
            "name": "sm_00000000-00009999.torrent",
            "filesize": len(self.pdf),
        }

        def fake_transfer_range(manifest, index, offset, length, stage, timeout):
            self.assertEqual((index, offset, length), (7, 42, 123456))
            (stage / "book").write_bytes(self.pdf)
            return stage / "book"

        with (
            patch.dict(os.environ, {"SWARMHOLLER_ZIP_CACHE": str(self.cache), "SWARMHOLLER_RANGE_FETCH": "1"}),
            patch.object(scimag_fetch.scimag, "lookup", return_value=[hit]),
            patch.object(scimag_fetch.scimag, "ROOT", self.root),
            patch.object(scimag_fetch, "_manifest", return_value=(self.manifest, "a" * 40)),
            patch.object(scimag_fetch, "select", return_value=(2, len(self.zip_bytes))),
            patch.object(scimag_fetch.sg_tunnel, "enabled", return_value=True),
            patch.object(
                scimag_fetch.byteoffset_index,
                "locate",
                return_value={"btih": "a" * 40, "index": 7, "offset": 42, "window": 123456},
            ),
            patch.object(scimag_fetch.retrieval, "transfer_range", side_effect=fake_transfer_range),
            patch.object(scimag_fetch.sg_tunnel, "fetch_torrent_range", side_effect=AssertionError("central directory must not be read")),
        ):
            saved = scimag_fetch.download("10.5555/range.test", self.out, timeout=30)
        self.assertEqual(saved.read_bytes(), self.pdf)


if __name__ == "__main__":
    unittest.main()
