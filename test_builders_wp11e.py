import contextlib
import hashlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import fetch as fetch_mod
import manifests
import scimag
import sg_tunnel


class ManifestBuilderTests(unittest.TestCase):
    def test_verify_accepts_crlf_info_hash_line(self):
        btih = "a" * 40
        output = b"Info Hash: " + btih.encode() + b"\r\n"
        with patch.object(manifests.subprocess, "check_output", return_value=output):
            self.assertEqual(manifests.verify(Path("demo.torrent"), btih), output)
        with patch.object(
            manifests.subprocess, "check_output",
            return_value=b"Info Hash: " + (b"b" * 40) + b"\r\n",
        ):
            with self.assertRaises(ValueError):
                manifests.verify(Path("demo.torrent"), btih)

    def test_retrieve_local_curl_uses_q_and_replaces_atomically(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            btih = "a" * 40
            name = "pilimi-zlib-1-100.torrent"
            payload = b"manifest"

            def fake_run(argv, **kwargs):
                output = Path(argv[argv.index("-o") + 1])
                output.write_bytes(payload)
                return SimpleNamespace(returncode=0)

            with (
                patch.object(sg_tunnel, "enabled", return_value=False),
                patch.object(manifests.subprocess, "run", side_effect=fake_run) as run,
                patch.object(manifests, "verify", return_value=b"") as verify,
            ):
                result = manifests.retrieve(btih, root, name, peers=False)
            self.assertEqual(result, root / (btih + ".torrent"))
            self.assertEqual(result.read_bytes(), payload)
            argv = run.call_args.args[0]
            self.assertEqual(argv[0], "curl")
            self.assertIn("-q", argv)
            self.assertIn("--proto", argv)
            verify.assert_called_once()


class ScimagBuilderTests(unittest.TestCase):
    def test_scimag_resume_flags_and_checksum_failure_deletes_part(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            input_path = root / "scimag.tsv.xz"
            part = input_path.with_suffix(".xz.part")
            self.enterContext(patch.object(scimag, "ROOT", root))
            self.enterContext(patch.object(scimag, "INPUT", input_path))
            self.enterContext(patch.object(scimag, "INDEX", root / "index"))

            def fake_run(argv, **kwargs):
                output = Path(argv[argv.index("-o") + 1])
                output.write_bytes(b"bad download")
                return SimpleNamespace(returncode=0)

            with patch.object(scimag.subprocess, "run", side_effect=fake_run) as run:
                with self.assertRaisesRegex(ValueError, "Checksum mismatch"):
                    scimag.build()
            self.assertFalse(part.exists())
            argv = run.call_args.args[0]
            self.assertIn("-C", argv)
            self.assertIn("-", argv)
            self.assertIn("--speed-limit", argv)
            self.assertEqual(argv[argv.index("--speed-limit") + 1], "1024")
            self.assertEqual(argv[argv.index("--speed-time") + 1], "60")
            self.assertNotIn("--max-time", argv)

    def test_scimag_xz_error_names_the_required_executable(self):
        with (
            patch.object(scimag.shutil, "which", return_value=None),
            patch.object(scimag.os, "name", "posix"),
        ):
            with self.assertRaisesRegex(OSError, "xz executable not found.*xz-utils"):
                scimag._xz_executable()


class FetchBuilderTests(unittest.TestCase):
    def test_parquet_fetch_resumes_and_deletes_bad_part(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            item = {
                "rfilename": "part.parquet",
                "lfs": {"sha256": "0" * 64},
            }

            def fake_run(argv, **kwargs):
                output = Path(argv[argv.index("-o") + 1])
                output.write_bytes(b"corrupt")
                return SimpleNamespace(returncode=0)

            with (
                contextlib.chdir(root),
                patch.object(fetch_mod, "meta", {"sha": "revision"}),
                patch.object(fetch_mod.shutil, "disk_usage") as usage,
                patch.object(fetch_mod.subprocess, "run", side_effect=fake_run) as run,
            ):
                usage.return_value.free = 10**15
                with self.assertRaises(ValueError):
                    fetch_mod.fetch(item)
            self.assertFalse((root / "part.part").exists())
            self.assertFalse((root / "part.parquet").exists())
            argv = run.call_args.args[0]
            self.assertEqual(argv[0], "curl")
            self.assertIn("-q", argv)
            self.assertIn("-C", argv)
            self.assertEqual(argv[argv.index("--speed-limit") + 1], "1024")
            self.assertEqual(argv[argv.index("--speed-time") + 1], "60")
            self.assertNotIn("--max-time", argv)


if __name__ == "__main__":
    unittest.main()
