import hashlib
import json
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import archive_map
import gather_manifests
import manifests
import net
import releases
import scimag
import scimag_fetch
import sg_tunnel
from test_archive_map import bencode


def valid_torrent():
    info = {
        b"name": b"book",
        b"length": 3,
        b"piece length": 16384,
        b"pieces": hashlib.sha1(b"abc").digest(),
    }
    return bencode({b"info": info}), hashlib.sha1(bencode(info)).hexdigest()


class NetTunnelTests(unittest.TestCase):
    def test_fetch_https_follows_redirects_through_tunnel(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "asset"
            calls = []

            def fake_fetch_http(url, output, limit, timeout, host=None):
                calls.append((url, limit, timeout, host))
                if url == "https://repo.example/start":
                    output.write_bytes(b"")
                    return {
                        "status": "302",
                        "redirect_url": "https://repo.example/final",
                        "size": 0,
                    }
                output.write_bytes(b"payload")
                return {"status": "200", "redirect_url": "", "size": 7}

            with (
                patch.object(sg_tunnel, "tunnel_host", return_value="sg-01"),
                patch.object(sg_tunnel, "fetch_http", side_effect=fake_fetch_http),
            ):
                net.fetch_https(
                    "https://repo.example/start", path, 100, time.monotonic() + 10
                )
            self.assertEqual(path.read_bytes(), b"payload")
            self.assertEqual(
                [c[0] for c in calls],
                ["https://repo.example/start", "https://repo.example/final"],
            )
            self.assertTrue(all(c[1] == 100 and c[3] == "sg-01" for c in calls))
            with self.assertRaises(ValueError):
                net.fetch_https("http://repo.example/x", path, 100, time.monotonic() + 5)

    def test_fetch_manifest_tunnel_worker_then_verify_and_publish(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / ("a" * 40 + ".torrent")
            calls = []

            def fake_fetch_http(url, output, limit, timeout, host=None):
                calls.append((url, limit, timeout, host))
                output.write_bytes(b"worker-bytes")
                return {"status": "200", "redirect_url": "", "size": 12}

            with (
                patch.object(sg_tunnel, "tunnel_host", return_value="sg-01"),
                patch.object(sg_tunnel, "fetch_http", side_effect=fake_fetch_http),
                patch.object(manifests, "verify", return_value=b"") as verify,
            ):
                net.fetch_manifest_tunnel(
                    "https://annas-archive.gl/dyn/small_file/torrents/books/a.torrent",
                    target,
                    "a" * 40,
                )
            self.assertEqual(target.read_bytes(), b"worker-bytes")
            verify.assert_called_once()
            self.assertEqual(verify.call_args.args[1], "a" * 40)
            self.assertEqual(len(calls), 1)
            self.assertTrue(
                calls[0][0].startswith(
                    "https://web.archive.org/web/20261210000000id_/https://annas-archive.gl/"
                )
            )
            self.assertEqual(calls[0][1], 128 * 1024**2)
            self.assertGreater(calls[0][2], 0)
            self.assertLessEqual(calls[0][2], 90)
            self.assertEqual(calls[0][3], "sg-01")


@unittest.skipUnless(shutil.which("aria2c"), "needs aria2c for manifest verification")
class ManifestCacheMissTunnelTests(unittest.TestCase):
    def _no_local_curl(self):
        real_run = subprocess.run

        def guarded_run(*args, **kwargs):
            command = args[0] if args else kwargs.get("args")
            if command and Path(str(command[0])).name.lower().startswith("curl"):
                raise AssertionError("local curl")
            return real_run(*args, **kwargs)

        return patch.object(subprocess, "run", side_effect=guarded_run)

    def test_release_cache_miss_uses_worker_never_local_curl(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            cache = root / "manifests"
            cache.mkdir()
            payload, btih = valid_torrent()
            inventory = root / "torrents.json"
            inventory.write_text(
                json.dumps(
                    [
                        {
                            "btih": btih,
                            "display_name": "archive-release.torrent",
                            "group_name": "books",
                            "url": "https://annas-archive.gl/dyn/small_file/torrents/books/a.torrent",
                        }
                    ]
                )
            )
            calls = []

            def fake_fetch_http(url, output, limit, timeout, host=None):
                calls.append((url, host))
                output.write_bytes(payload)
                return {"status": "200", "redirect_url": "", "size": len(payload)}

            self.enterContext(patch.object(releases, "INVENTORY", inventory))
            releases._inventory.cache_clear()
            self.enterContext(patch.object(gather_manifests, "CACHE", cache))
            self.enterContext(
                patch.object(gather_manifests, "fetch", side_effect=AssertionError("local fetch"))
            )
            with (
                patch.object(sg_tunnel, "enabled", return_value=True),
                patch.object(sg_tunnel, "tunnel_host", return_value="sg-01"),
                patch.object(sg_tunnel, "fetch_http", side_effect=fake_fetch_http),
                self._no_local_curl(),
            ):
                result = releases.cached_manifest(
                    {"name": "archive-release.torrent", "btih": btih}
                )
            self.assertEqual(result, cache / (btih + ".torrent"))
            self.assertEqual(result.read_bytes(), payload)
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][1], "sg-01")

    def test_invalid_display_name_falls_through_to_cache_fetch(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            cache = root / "manifests"
            cache.mkdir()
            payload, btih = valid_torrent()
            display = root / "archive-release.torrent"
            display.write_bytes(b"not this torrent")
            inventory = root / "torrents.json"
            inventory.write_text(
                json.dumps(
                    [
                        {
                            "btih": btih,
                            "display_name": display.name,
                            "group_name": "books",
                            "url": "https://annas-archive.gl/dyn/small_file/torrents/books/a.torrent",
                        }
                    ]
                )
            )
            self.enterContext(patch.object(releases, "INVENTORY", inventory))
            releases._inventory.cache_clear()
            self.enterContext(patch.object(gather_manifests, "CACHE", cache))
            with (
                patch.object(sg_tunnel, "enabled", return_value=True),
                patch.object(
                    net,
                    "fetch_manifest_tunnel",
                    side_effect=lambda url, target, digest: (
                        target.write_bytes(payload) or target
                    ),
                ) as fetch_tunnel,
                patch.object(
                    gather_manifests, "fetch", side_effect=AssertionError("local fetch")
                ),
            ):
                result = releases.cached_manifest(
                    {"name": display.name, "btih": btih}
                )
            self.assertEqual(result, cache / (btih + ".torrent"))
            fetch_tunnel.assert_called_once()
            self.assertEqual(result.read_bytes(), payload)

    def test_scimag_manifest_cache_miss_uses_worker(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            cache = root / "cache"
            cache.mkdir()
            payload, btih = valid_torrent()
            hit = {
                "md5": "c" * 32,
                "name": "sm_00000000-00099999.torrent",
                "zip_name": "libgen.scimag00000000-00000999.zip",
            }
            (root / "torrents.json").write_text(
                json.dumps(
                    [
                        {
                            "btih": btih,
                            "display_name": hit["name"],
                            "group_name": "scihub",
                            "url": "https://annas-archive.gl/dyn/small_file/torrents/scihub/a.torrent",
                        }
                    ]
                )
            )
            calls = []

            def fake_fetch_http(url, output, limit, timeout, host=None):
                calls.append((url, host))
                output.write_bytes(payload)
                return {"status": "200", "redirect_url": "", "size": len(payload)}

            self.enterContext(patch.object(scimag, "ROOT", root))
            self.enterContext(patch.object(scimag_fetch.gather_manifests, "CACHE", cache))
            self.enterContext(
                patch.object(
                    scimag_fetch.gather_manifests,
                    "fetch",
                    side_effect=AssertionError("local fetch"),
                )
            )
            with (
                patch.object(sg_tunnel, "enabled", return_value=True),
                patch.object(sg_tunnel, "tunnel_host", return_value="sg-01"),
                patch.object(sg_tunnel, "fetch_http", side_effect=fake_fetch_http),
                self._no_local_curl(),
            ):
                path, returned_btih = scimag_fetch._manifest(hit)
            self.assertEqual(returned_btih, btih)
            self.assertEqual(path, cache / (btih + ".torrent"))
            self.assertEqual(path.read_bytes(), payload)
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][1], "sg-01")


if __name__ == "__main__":
    unittest.main()
