import hashlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

import scimag_fetch as sf
import job_progress
from test_retrieval import encode


@unittest.skipUnless(shutil.which("aria2c"), "needs aria2c")
class SciMagFetch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "out"
        self.paper = b"%PDF-1.4\nAn original synthetic test payload\n%%EOF\n"
        self.hit = {
            "md5": hashlib.md5(self.paper).hexdigest(),
            "name": "sm_00000000-00099999.torrent",
            "zip_name": "libgen.scimag00000000-00000999.zip",
        }
        data = io.BytesIO()
        with ZipFile(data, "w", ZIP_DEFLATED) as z:
            z.writestr("irrelevant.pdf", b"%PDF-other")
            z.writestr("../../escape.pdf", self.paper)
        self.payload = data.getvalue()
        info = {
            b"name": b"00000000",
            b"piece length": 16384,
            b"pieces": hashlib.sha1(b"x" + self.payload).digest(),
            b"files": [
                {b"length": 1, b"path": [b"not-this.zip"]},
                {
                    b"length": len(self.payload),
                    b"path": [self.hit["zip_name"].encode()],
                },
            ],
        }
        (self.root / self.hit["name"]).write_bytes(encode({b"info": info}))
        self.btih = hashlib.sha1(encode(info)).hexdigest()
        (self.root / "torrents.json").write_text(
            json.dumps(
                [
                    dict(
                        display_name=self.hit["name"],
                        group_name="scihub",
                        url="",
                        btih=self.btih,
                    )
                ]
            )
        )
        self.enterContext(patch.object(sf.scimag, "ROOT", self.root))
        self.enterContext(patch.object(sf.scimag, "lookup", return_value=[self.hit]))
        self.transfer = self.enterContext(
            patch.object(sf.retrieval, "transfer", side_effect=self.deliver)
        )

    def deliver(self, path, idx, stage, timeout, expected_size=None):
        self.assertEqual(idx, 2)
        self.last_transfer = {"timeout": timeout, "expected_size": expected_size}
        archive = stage / "book"
        archive.write_bytes(self.payload)
        return archive

    def test_single_pdf(self):
        saved = sf.download("10.1234/demo", self.out)
        self.assertEqual(saved.read_bytes(), self.paper)
        self.assertEqual(list(self.out.iterdir()), [saved])
        self.assertFalse((self.root / "escape.pdf").exists())
        with self.assertRaises(FileExistsError):
            sf.download("10.1234/demo", self.out)
        self.transfer.assert_called_once()
        self.assertEqual(self.last_transfer["expected_size"], len(self.payload))

    def test_source_archive_is_registered_and_removed_before_return(self):
        staged = []
        with job_progress.tracking_intermediates(
            lambda path, size: staged.append((path, size))
        ):
            saved = sf.download("10.1234/demo", self.out)
        self.assertEqual(len(staged), 1)
        archive, size = staged[0]
        self.assertEqual(archive.name, "book")
        self.assertEqual(size, len(self.payload))
        self.assertFalse(archive.exists())
        self.assertFalse(archive.parent.exists())
        self.assertEqual(saved.read_bytes(), self.paper)
        self.assertEqual(list(self.out.iterdir()), [saved])

    def test_bad_md5(self):
        self.hit["md5"] = "f" * 32
        staged = []
        with job_progress.tracking_intermediates(
            lambda path, size: staged.append((path, size))
        ):
            with self.assertRaisesRegex(ValueError, "No PDF"):
                sf.download("10.1234/demo", self.out)
        self.assertEqual(len(staged), 1)
        self.assertFalse(staged[0][0].exists())
        self.assertFalse(staged[0][0].parent.exists())
        self.assertEqual(list(self.out.iterdir()), [])

    def test_missing_zip(self):
        self.hit["zip_name"] = "something.zip"
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            sf.download("10.1234/demo", self.out)
        self.transfer.assert_not_called()

    def test_space(self):
        with patch("scimag_fetch.shutil.disk_usage") as usage:
            usage.return_value.free = 1
            with self.assertRaises(OSError):
                sf.download("10.1234/demo", self.out)
            self.transfer.assert_not_called()

    def test_large_archive_gets_scaled_timeout_capped_at_six_hours(self):
        seen = {}
        size = 639_239_751

        def capture(path, idx, stage, timeout, expected_size=None):
            seen.update(timeout=timeout, expected_size=expected_size)
            raise RuntimeError("stop after capture")

        with (
            patch.object(sf, "select", return_value=(2, size)),
            patch.object(sf.shutil, "disk_usage") as usage,
            patch.object(sf.retrieval, "transfer", side_effect=capture),
        ):
            usage.return_value.free = 10**12
            with self.assertRaisesRegex(RuntimeError, "stop after capture"):
                sf.download("10.1234/demo", self.out, timeout=600)
        self.assertEqual(seen, {"timeout": 6 * 3600, "expected_size": size})
