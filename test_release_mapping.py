import unittest
from unittest.mock import patch

import byteoffset_index
import releases


class ReleaseMappingTests(unittest.TestCase):
    def test_byteoffset_precedes_container_paths_and_marks_exact_file(self):
        row = {
            "md5": "a" * 32,
            "filesize": 1234,
            "title": "sample",
            "torrent_paths": [
                {"torrent_path": "pack.torrent", "file_level1": "", "file_level2": "inside.zip"}
            ],
        }
        with (
            patch.object(
                byteoffset_index,
                "locate",
                return_value={"btih": "b" * 40, "index": 7, "offset": 99},
            ),
            patch("archive_map.release_meta", return_value={"display_name": "pack.torrent", "group_name": "upload", "seeders": 9}),
            patch.object(releases, "ref", return_value={"url": "https://example.invalid/pack", "group_name": "upload"}),
        ):
            rows = list(releases.native_releases(row))
        self.assertEqual(len(rows), 1)
        hit = rows[0]
        self.assertTrue(hit["byteoffset"])
        self.assertEqual((hit["index"], hit["byte_start"], hit["size"]), (7, 99, 1234))
        self.assertEqual(hit["seeders"], 9)


if __name__ == "__main__":
    unittest.main()
