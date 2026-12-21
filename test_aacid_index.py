import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import aacid_index


def encode(value):
    if isinstance(value, int):
        return b"i" + str(value).encode() + b"e"
    if isinstance(value, bytes):
        return str(len(value)).encode() + b":" + value
    if isinstance(value, list):
        return b"l" + b"".join(map(encode, value)) + b"e"
    return b"d" + b"".join(encode(k) + encode(v) for k, v in sorted(value.items())) + b"e"


class AacidIndexTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = self.root / "cache"
        self.cache.mkdir()
        info = {
            b"name": b"release",
            b"piece length": 16384,
            b"pieces": b"x" * 20,
            b"files": [
                {b"length": 123, b"path": [b"aacid__upload_files_x__one"]},
                {b"length": 456, b"path": [b"other-name.pdf"]},
            ],
        }
        self.btih = hashlib.sha1(encode(info)).hexdigest()
        (self.cache / (self.btih + ".torrent")).write_bytes(encode({b"info": info}))
        parked = "b" * 40
        (self.cache / (parked + ".torrent")).write_bytes(b"not parsed because parked")
        self.records = [
            {
                "btih": self.btih,
                "display_name": "release.torrent",
                "group_name": "upload",
                "seeders": 7,
                "added_to_torrents_list_at": "2025-01-01",
            },
            {
                "btih": parked,
                "display_name": "parked.torrent",
                "group_name": "r_collection",
                "seeders": 0,
                "added_to_torrents_list_at": "2026-08-01",
            },
        ]
        self.inventory = self.root / "torrents.json"
        self.inventory.write_text(json.dumps(self.records), encoding="utf-8")
        self.db = self.root / "aacid.db"

    def test_build_lookup_and_parked_exclusion(self):
        self.assertEqual(aacid_index.build(self.inventory, self.cache, self.db), 1)
        found = aacid_index.lookup("aacid__upload_files_x__one", self.db)
        self.assertEqual(found["btih"], self.btih)
        self.assertEqual(found["idx"], 1)
        self.assertEqual(found["size"], 123)
        self.assertEqual(found["seeders"], 7)
        self.assertIsNone(aacid_index.lookup("other-name.pdf", self.db))
        status = aacid_index.status(self.db)
        self.assertEqual((status["releases"], status["files"]), (1, 1))
        self.assertEqual(aacid_index.build(self.inventory, self.cache, self.db), 0)


if __name__ == "__main__":
    unittest.main()
