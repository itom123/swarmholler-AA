import compression.zstd as zstd
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import byteoffset_index
import byteoffset_fetch


def encode(value):
    if isinstance(value, int):
        return b"i" + str(value).encode() + b"e"
    if isinstance(value, bytes):
        return str(len(value)).encode() + b":" + value
    if isinstance(value, list):
        return b"l" + b"".join(map(encode, value)) + b"e"
    return b"d" + b"".join(encode(k) + encode(v) for k, v in sorted(value.items())) + b"e"


class ByteoffsetIndexTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = self.root / "cache"
        self.cache.mkdir()
        info = {
            b"name": b"pack",
            b"piece length": 16384,
            b"pieces": b"x" * 20,
            b"files": [
                {b"length": 100, b"path": [b"one"]},
                {b"length": 200, b"path": [b"two"]},
            ],
        }
        self.btih = hashlib.sha1(encode(info)).hexdigest()
        (self.cache / (self.btih + ".torrent")).write_bytes(encode({b"info": info}))
        self.inventory = self.root / "torrents.json"
        self.inventory.write_text(json.dumps([{"display_name": "pack.torrent", "btih": self.btih}]))
        lines = []
        for digest, start in (("1" * 32, 50), ("2" * 32, 150), ("3" * 32, 400)):
            lines.append(json.dumps({"metadata": {"md5": digest, "torrent_filename": "pack.torrent", "byte_start": start}}) + "\n")
        self.meta = self.root / "offsets.zst"
        self.meta.write_bytes(zstd.compress("".join(lines).encode()))
        self.db = self.root / "offsets.db"

    def test_build_lookup_and_locate(self):
        result = byteoffset_index.build(self.meta, self.inventory, self.db)
        self.assertEqual(result["count"], 3)
        found = byteoffset_index.locate("2" * 32, self.cache, self.db)
        self.assertEqual(found["btih"], self.btih)
        self.assertEqual((found["index"], found["offset"]), (2, 50))
        self.assertEqual(byteoffset_index.locate("1" * 32, self.cache, self.db)["index"], 1)
        self.assertIsNone(byteoffset_index.locate("f" * 32, self.cache, self.db))
        self.assertEqual(byteoffset_index.status(self.db)["count"], 3)

    def test_a_size_is_the_way_to_the_next_file(self):
        lines = [
            json.dumps({"metadata": {"md5": digest, "torrent_filename": "pack.torrent", "byte_start": start}}) + "\n"
            for digest, start in (("1" * 32, 512), ("2" * 32, 5632))
        ]
        self.meta.write_bytes(zstd.compress("".join(lines).encode()))
        byteoffset_index.build(self.meta, self.inventory, self.db)
        sizes = [byteoffset_index.size(digest, self.db) for digest in ("1" * 32, "2" * 32, "3" * 32, "no digest")]
        self.assertEqual(sizes, [4608, 0, 0, 0])
        self.assertEqual(byteoffset_index.size("1" * 32, self.root / "absent.db"), 0)

    def test_the_load_is_all_blocks_that_the_file_touches(self):
        byteoffset_index.build(self.meta, self.inventory, self.db)
        loads = [byteoffset_index.load(digest, self.cache, self.db) for digest in ("1" * 32, "2" * 32, "f" * 32)]
        self.assertEqual(loads, [16384, 16384, 0])
        self.assertEqual(byteoffset_index.load("1" * 32, self.root / "absent", self.db), 0)
        with patch.object(byteoffset_index, "_piece_length", side_effect=ValueError):
            self.assertEqual(byteoffset_index.load("1" * 32, self.cache, self.db), 0)
        with patch.object(byteoffset_index, "_piece_length", return_value=64):
            self.assertEqual([byteoffset_index.load(digest, self.cache, self.db) for digest in ("1" * 32, "2" * 32)], [192, 320])
            self.assertEqual(byteoffset_index.load("2" * 32, self.cache, self.db, hint=10**6), 320)

    def test_generic_length_detection_for_tar_padded_epub(self):
        import hashlib

        book = b"PK\x03\x04" + b"epub payload" * 100
        padded = book + b"\x00" * 512
        digest = hashlib.md5(book).hexdigest()
        self.assertEqual(byteoffset_fetch.verified_length(padded, digest), len(book))
        self.assertEqual(byteoffset_fetch.verified_length(padded, digest, hint=len(book)), len(book))
        self.assertIsNone(byteoffset_fetch.verified_length(padded, "0" * 32, hint=len(book)))


if __name__ == "__main__":
    unittest.main()
