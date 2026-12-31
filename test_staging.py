import io
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.append(str(ROOT / "babel"))

import fsutil
import reader_engine


def rights(path):
    said = subprocess.run(["icacls", str(path)], capture_output=True, check=True, timeout=30).stdout
    return sorted(said.replace(os.fsencode(str(path)), b"").split(b"\r\n\r\n")[0].split())


class Staging(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        if sys.platform == "win32":
            subprocess.run(["icacls", str(self.home), "/grant", "*S-1-5-11:(OI)(CI)(RX)"], capture_output=True, check=True, timeout=30)

    def test_a_staging_folder_goes_away_also_after_a_fault(self):
        with self.assertRaises(ValueError), fsutil.staging(self.home, ".incoming-") as place:
            (place / "part").write_bytes(b"made up")
            raise ValueError
        self.assertEqual(list(self.home.iterdir()), [])

    def test_two_at_the_same_time_have_their_own_folder(self):
        with fsutil.staging(self.home, ".incoming-") as one, fsutil.staging(self.home, ".incoming-") as other:
            self.assertNotEqual(one, other)
            self.assertTrue(one.name.startswith(".incoming-") and one.parent == self.home)

    @unittest.skipUnless(sys.platform == "win32", "rights of Windows")
    def test_a_published_file_has_the_rights_of_its_folder(self):
        beside = self.home / "beside"
        beside.write_bytes(b"made up")
        with fsutil.staging(self.home, ".swarmholler-") as place:
            (place / "book").write_bytes(b"made up")
            fsutil.publish(place / "book", self.home / "book")
        self.assertEqual(rights(self.home / "book"), rights(beside))

    @unittest.skipUnless(sys.platform == "win32", "rights of Windows")
    def test_the_engine_has_the_rights_of_its_folder(self):
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w") as made:
            made.writestr("folio/js/main.js", "made up")
        same = self.home / "same"
        (same / "js").mkdir(parents=True)
        (same / "js" / "main.js").write_text("made up")
        ready = reader_engine.install(self.home, lambda target, _: target.write_bytes(packed.getvalue()), "0123456789abcdef", reader_engine.content_of(same))
        for name in ("", "js", "js/main.js"):
            self.assertEqual(rights(ready / name), rights(same / name), name)


if __name__ == "__main__":
    unittest.main()
