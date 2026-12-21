import io
import json
import os
import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import download_jobs
import fsutil
import sg_tunnel
import sg_worker


class TunnelErrorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "out.bin"

    def _run_script(self, stderr_text, code):
        script = (
            "import sys\n"
            "sys.stdin.buffer.readline()\n"
            f"sys.stderr.write({stderr_text!r})\n"
            "sys.stderr.flush()\n"
            f"raise SystemExit({code})\n"
        )
        with patch.object(sg_tunnel, "worker_argv", return_value=[sys.executable, "-c", script]):
            return sg_tunnel.fetch_http(
                "https://example.invalid/file", self.out, 1000, 5, host="test-host"
            )

    def test_nonzero_exit_without_event_is_typed_tunnel_failure(self):
        with self.assertRaises(sg_tunnel.TunnelUnavailable) as caught:
            self._run_script("Permission denied (publickey)\n", 255)
        self.assertIn("Permission denied", str(caught.exception))
        self.assertNotIn("peer availability", str(caught.exception).lower())
        self.assertIn("Permission denied", sg_tunnel.health()["last_error"])

    def test_worker_error_and_stall_are_distinct_exceptions(self):
        prefix = sg_tunnel.EVENT_PREFIX
        with self.assertRaises(sg_tunnel.WorkerError) as caught:
            self._run_script(
                prefix
                + json.dumps({"event": "error", "kind": "worker", "message": "disk full"})
                + "\n",
                1,
            )
        self.assertEqual(caught.exception.kind, "worker")
        self.assertIn("disk full", str(caught.exception))
        with self.assertRaises(sg_tunnel.TransferStalled):
            self._run_script(
                prefix
                + json.dumps(
                    {"event": "error", "kind": "stalled", "message": "no data arrived"}
                )
                + "\n",
                125,
            )

    def test_worker_argv_rejects_flag_like_alias(self):
        self.assertEqual(sg_tunnel.DEFAULT_HOST, "swarmholler-worker")
        with self.assertRaises(ValueError):
            sg_tunnel.worker_argv("-oProxyCommand=bad")
        argv = sg_tunnel.worker_argv("sg-01")
        marker = argv.index("--")
        self.assertEqual(argv[marker : marker + 3], ["--", "sg-01", "runuser"])
        with patch.dict(os.environ, {"SWARMHOLLER_WORKER_FORCED": "1"}):
            forced = sg_tunnel.worker_argv("sg-01")
        self.assertEqual(forced[-1], "sg-01")
        self.assertNotIn("runuser", forced)
        default_worker = sg_tunnel.worker_argv("swarmholler-worker")
        self.assertEqual(default_worker[-1], "swarmholler-worker")
        self.assertNotIn("runuser", default_worker)


class WorkerRequestTests(unittest.TestCase):
    def request(self, header):
        raw = json.dumps(header).encode() + b"\n"
        stdin = SimpleNamespace(buffer=io.BytesIO(raw))
        with patch.object(sg_worker.sys, "stdin", stdin):
            return sg_worker._request()

    def test_http_requires_public_dns_and_public_resolution(self):
        with self.assertRaises(ValueError):
            self.request(
                {"mode": "http", "url": "https://127.0.0.1/x", "max_filesize": 100, "timeout": 5}
            )
        with self.assertRaises(ValueError):
            self.request(
                {"mode": "http", "url": "https://localhost/x", "max_filesize": 100, "timeout": 5}
            )
        private = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 443))]
        with patch.object(sg_worker.socket, "getaddrinfo", return_value=private):
            with self.assertRaisesRegex(ValueError, "non-public"):
                self.request(
                    {"mode": "http", "url": "https://files.example/x", "max_filesize": 100, "timeout": 5}
                )
        public = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
        with patch.object(sg_worker.socket, "getaddrinfo", return_value=public):
            parsed = self.request(
                {"mode": "http", "url": "https://files.example/x", "max_filesize": 100, "timeout": 5}
            )
        self.assertEqual(parsed["_resolved_address"], "93.184.216.34")

    def test_peer_request_bounds_stall_and_expected_size(self):
        raw = (
            json.dumps(
                {
                    "mode": "torrent",
                    "index": 0,
                    "manifest_len": 3,
                    "timeout": 30,
                    "stall_seconds": 1,
                    "expected_size": 10,
                }
            ).encode()
            + b"\nabc"
        )
        stdin = SimpleNamespace(buffer=io.BytesIO(raw))
        with patch.object(sg_worker.sys, "stdin", stdin):
            parsed = sg_worker._request()
        self.assertEqual(parsed["manifest"], b"abc")
        self.assertEqual(parsed["expected_size"], 10)
        self.assertEqual(parsed["stall_seconds"], 1.0)

    def test_range_and_metadata_requests_validate(self):
        raw = (
            json.dumps(
                {
                    "mode": "range",
                    "index": 2,
                    "offset": 100,
                    "length": 500,
                    "manifest_len": 3,
                    "timeout": 30,
                }
            ).encode()
            + b"\nabc"
        )
        with patch.object(sg_worker.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(raw))):
            parsed = sg_worker._request()
        self.assertEqual(parsed["mode"], "range")
        self.assertEqual((parsed["offset"], parsed["length"]), (100, 500))
        meta = json.dumps({"mode": "metadata", "btih": "a" * 40, "timeout": 20}).encode() + b"\n"
        with patch.object(sg_worker.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(meta))):
            parsed = sg_worker._request()
        self.assertEqual(parsed["btih"], "a" * 40)
        bad = json.dumps({"mode": "metadata", "btih": "xyz", "timeout": 20}).encode() + b"\n"
        with patch.object(sg_worker.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(bad))):
            with self.assertRaises(ValueError):
                sg_worker._request()


class FilesystemTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_publish_falls_back_to_atomic_rename_and_refuses_overwrite(self):
        staged = self.root / "staged"
        target = self.root / "target"
        staged.write_bytes(b"complete")
        with patch.object(fsutil.os, "link", side_effect=OSError("hard links unsupported")):
            fsutil.publish(staged, target)
        self.assertFalse(staged.exists())
        self.assertEqual(target.read_bytes(), b"complete")
        staged.write_bytes(b"new")
        with self.assertRaises(FileExistsError):
            fsutil.publish(staged, target)
        self.assertEqual(target.read_bytes(), b"complete")

    def test_remove_with_retry_survives_transient_sharing_violation(self):
        target = self.root / "locked"
        target.write_bytes(b"x")
        real_unlink = Path.unlink
        calls = {"n": 0}

        def flaky(path, *args, **kwargs):
            calls["n"] += 1
            if calls["n"] <= 2:
                raise PermissionError("temporarily locked")
            return real_unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", flaky):
            fsutil.remove_with_retry(target, total_seconds=1, interval=0.001)
        self.assertFalse(target.exists())
        self.assertEqual(calls["n"], 3)


class JobErrorTests(unittest.TestCase):
    def test_tunnel_failure_is_not_reported_as_peer_starvation(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        manager = download_jobs.JobManager(
            lambda *args, **kwargs: [],
            root / "downloads",
            root / "jobs.db",
            workers=1,
            timeout=10,
            retention_seconds=0,
        )
        self.addCleanup(manager.shutdown)
        with patch.object(
            manager,
            "_obtain",
            side_effect=sg_tunnel.TunnelUnavailable(
                "jump tunnel exited with code 255: Permission denied (publickey)"
            ),
        ):
            job = manager.submit(
                {"mode": "file", "md5": "d" * 32, "id": "source-1"}, "client-123"
            )
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                row = manager.get_job(job["id"])
                if row["status"] == "failed":
                    break
                time.sleep(0.02)
        self.assertEqual(row["status"], "failed")
        self.assertIn("over SSH", row["error"])
        self.assertIn("Permission denied", row["error"])
        self.assertNotIn("peer availability", row["error"].lower())
        self.assertEqual(row["fail_stage"], "resolve")


if __name__ == "__main__":
    unittest.main()
