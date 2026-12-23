import hashlib
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import sg_tunnel
from retrieval import download, select, torrent_timeout


def encode(value):
    if isinstance(value, int):
        return b"i" + str(value).encode() + b"e"
    if isinstance(value, bytes):
        return str(len(value)).encode() + b":" + value
    if isinstance(value, list):
        return b"l" + b"".join(map(encode, value)) + b"e"
    return (
        b"d" + b"".join(encode(k) + encode(v) for k, v in sorted(value.items())) + b"e"
    )


class Tracker(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        params = parse_qs(urlsplit(self.path).query)
        peers = b""
        if params.get("left") == ["0"]:
            self.server.port = int(params["port"][0])
            self.server.ready.set()
        elif self.server.ready.is_set():
            peers = socket.inet_aton("127.0.0.1") + struct.pack("!H", self.server.port)
        data = encode({b"interval": 2, b"peers": peers})
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@unittest.skipUnless(shutil.which("aria2c"), "needs aria2c")
class Retrieval(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.out = root / "out"
        self.tracker = ThreadingHTTPServer(("127.0.0.1", 0), Tracker)
        self.addCleanup(self.tracker.server_close)
        self.tracker.ready = threading.Event()
        self.seed = root / "seed"
        folder = self.seed / "sample"
        folder.mkdir(parents=True)
        self.book = b"An original sample book.\n" * 1400
        files = [b"before" * 5000, self.book, b"after" * 12000]
        for i, data in enumerate(files):
            (folder / str(i + 1)).write_bytes(data)
        allbytes = b"".join(files)
        pieces = b"".join(
            hashlib.sha1(allbytes[i : i + 16384]).digest()
            for i in range(0, len(allbytes), 16384)
        )
        info = {
            b"name": b"sample",
            b"files": [
                {b"length": len(f), b"path": [str(i + 1).encode()]}
                for i, f in enumerate(files)
            ],
            b"piece length": 16384,
            b"pieces": pieces,
            b"private": 1,
        }
        self.path = root / "demo.torrent"
        self.path.write_bytes(
            encode(
                {
                    b"announce": f"http://127.0.0.1:{self.tracker.server_port}/announce".encode(),
                    b"info": info,
                }
            )
        )
        self.hit = dict(
            md5=hashlib.md5(self.book).hexdigest(),
            btih=hashlib.sha1(encode(info)).hexdigest(),
            source_id=2,
            format="txt",
        )

    def test_loopback(self):
        threading.Thread(target=self.tracker.serve_forever, daemon=True).start()
        self.addCleanup(self.tracker.shutdown)
        with subprocess.Popen(
            [
                "aria2c",
                "--no-conf",
                "--disable-ipv6=true",
                "--enable-dht=false",
                "--enable-dht6=false",
                "--enable-peer-exchange=false",
                "--interface=127.0.0.1",
                "--check-integrity=true",
                "--seed-time=1",
                "--dir=" + str(self.seed),
                str(self.path),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as proc:
            try:
                self.assertTrue(self.tracker.ready.wait(8))
                saved = download(self.path, self.hit, self.out, timeout=22, local=True)
                self.assertEqual(saved.read_bytes(), self.book)
                self.assertEqual(list(self.out.iterdir()), [saved])
                with self.assertRaises(FileExistsError):
                    download(self.path, self.hit, self.out, local=True)
            finally:
                proc.terminate()

    def test_loopback_through_sg_tunnel_protocol(self):
        threading.Thread(target=self.tracker.serve_forever, daemon=True).start()
        self.addCleanup(self.tracker.shutdown)
        worker_root = self.path.parent / "worker-tmp"
        worker_script = Path(__file__).with_name("sg_worker.py")
        with subprocess.Popen(
            [
                "aria2c",
                "--no-conf",
                "--disable-ipv6=true",
                "--enable-dht=false",
                "--enable-dht6=false",
                "--enable-peer-exchange=false",
                "--interface=127.0.0.1",
                "--check-integrity=true",
                "--seed-time=1",
                "--dir=" + str(self.seed),
                str(self.path),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as proc:
            try:
                self.assertTrue(self.tracker.ready.wait(8))
                with (
                    patch.object(sg_tunnel, "tunnel_host", return_value="sg-01"),
                    patch.object(
                        sg_tunnel,
                        "worker_argv",
                        return_value=[sys.executable, "-u", str(worker_script)],
                    ),
                    patch.dict(os.environ, {"SWARMHOLLER_WORKER_TMP": str(worker_root)}),
                ):
                    saved = download(self.path, self.hit, self.out, timeout=22)
                self.assertEqual(saved.read_bytes(), self.book)
                self.assertEqual(list(self.out.iterdir()), [saved])
                self.assertEqual(list(worker_root.glob("swarmholler-*")), [])
            finally:
                proc.terminate()

    def test_loopback_ranged_piece_fetch_through_worker(self):
        bundle = Path(__file__).resolve().parent / ".venv-bundle" / "Scripts" / "python.exe"
        if not bundle.is_file():
            self.skipTest("bundle Python with libtorrent is not available")
        threading.Thread(target=self.tracker.serve_forever, daemon=True).start()
        self.addCleanup(self.tracker.shutdown)
        worker_root = self.path.parent / "worker-range-tmp"
        worker_script = Path(__file__).with_name("sg_worker.py")
        with subprocess.Popen(
            [
                "aria2c", "--no-conf", "--disable-ipv6=true", "--enable-dht=false",
                "--enable-dht6=false", "--enable-peer-exchange=false", "--interface=127.0.0.1",
                "--check-integrity=true", "--seed-time=1", "--dir=" + str(self.seed), str(self.path),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as proc:
            try:
                self.assertTrue(self.tracker.ready.wait(8))
                out = self.out / "range.bin"
                with (
                    patch.object(sg_tunnel, "tunnel_host", return_value="range-test"),
                    patch.object(
                        sg_tunnel,
                        "worker_argv",
                        return_value=[str(bundle), "-u", str(worker_script)],
                    ),
                    patch.dict(os.environ, {"SWARMHOLLER_WORKER_TMP": str(worker_root)}),
                ):
                    sg_tunnel.fetch_torrent_range(
                        self.path, 2, 100, 5000, out, timeout=25, host="range-test"
                    )
                self.assertEqual(out.read_bytes(), self.book[100:5100])
                self.assertEqual(list(worker_root.glob("swarmholler-*")), [])
            finally:
                proc.terminate()

    def test_missing_and_space(self):
        with self.assertRaises(ValueError):
            select(self.path, dict(self.hit, source_id=42))
        with patch("retrieval.shutil.disk_usage") as usage:
            usage.return_value.free = 1
            with self.assertRaises(OSError):
                download(self.path, self.hit, self.out, local=True)

    def test_torrent_timeout_scales_with_size(self):
        self.assertEqual(torrent_timeout(0, 600), 600)
        self.assertEqual(torrent_timeout(5 * 1024 * 1024, 600), 600)
        self.assertEqual(torrent_timeout(22933680, 600), 1620)
        self.assertEqual(torrent_timeout(256 * 1024 * 1024, 600), 15660)
        self.assertEqual(torrent_timeout(100, 5000), 5000)
        self.assertEqual(torrent_timeout(700 * 1024 * 1024, 600), 6 * 3600)
        with patch.dict(os.environ, {"SWARMHOLLER_MAX_TRANSFER_SECONDS": "1200"}):
            self.assertEqual(torrent_timeout(700 * 1024 * 1024, 600), 1200)

    def test_bad_digest(self):
        def wrong(cmd, **kwargs):
            folder = Path(next(s[6:] for s in cmd if s.startswith("--dir=")))
            (folder / "book").write_bytes(b"x" * len(self.book))

        with (
            patch("retrieval.select", return_value=(2, len(self.book))),
            patch("retrieval.subprocess.run", side_effect=wrong),
        ):
            with self.assertRaisesRegex(ValueError, "MD5 mismatch"):
                download(self.path, self.hit, self.out, local=True)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_byteoffset_download_uses_ranged_fetch_and_md5(self):
        content = b"%PDF-1.7 ranged payload\n" * 100
        digest = hashlib.md5(content).hexdigest()
        hit = {
            "md5": digest,
            "btih": "b" * 40,
            "source_id": "native:" + digest + ":byteoffset",
            "format": "pdf",
            "name": "pack.torrent",
            "index": 7,
            "size": len(content),
            "byte_start": 1234,
            "byteoffset": True,
        }

        def fake_range(path, index, offset, length, stage, timeout):
            self.assertEqual((index, offset, length), (7, 1234, 50000))
            (stage / "book").write_bytes(content)
            return stage / "book"

        with (
            patch("retrieval.transfer_range", side_effect=fake_range),
            patch("byteoffset_index.locate", return_value={"btih": "b" * 40, "index": 7, "offset": 1234, "window": 50000}),
        ):
            saved = download(self.path, hit, self.out)
        self.assertEqual(saved.read_bytes(), content)
        self.assertEqual(list(self.out.iterdir()), [saved])
