import hashlib
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

import ebook_convert

ROOT = Path(__file__).resolve().parent
REAL_LIT = ROOT / "test_fixtures" / "sample-legacy.lit"


class EbookConvertTests(unittest.TestCase):
    def test_paths_and_format_detection(self):
        root = Path("downloads")
        self.assertTrue(ebook_convert.needs_epub(root / "abc.lit"))
        self.assertTrue(ebook_convert.needs_epub(root / "abc.fb2.zip"))
        self.assertFalse(ebook_convert.needs_epub(root / "abc.epub"))
        self.assertFalse(ebook_convert.needs_epub(root / "abc.pdf"))
        self.assertEqual(
            ebook_convert.converted_path(root / "abc.fb2.zip"), root / "abc.epub"
        )
        self.assertEqual(
            ebook_convert.converted_path(root / "abc.lit"), root / "abc.epub"
        )

    def test_validation_rejects_non_epub(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "fake.epub"
            fake.write_bytes(b"not an epub")
            with self.assertRaises(ebook_convert.EbookConversionError):
                ebook_convert.validate_epub(fake)

    @unittest.skipUnless(
        REAL_LIT.exists() and ebook_convert.converter_path(),
        "needs the real LIT fixture and Calibre ebook-convert",
    )
    def test_real_lit_conversion_produces_readable_epub(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / REAL_LIT.name
            shutil.copy2(REAL_LIT, raw)
            self.assertEqual(
                hashlib.md5(raw.read_bytes()).hexdigest(),
                "e115e532af1dfae0c662de383819dbfc",
            )
            target = ebook_convert.convert_to_epub(
                raw,
                title="A Girls Diary",
                authors="Freud, Sigmund",
                timeout=120,
            )
            self.assertEqual(target, raw.with_suffix(".epub"))
            self.assertGreater(target.stat().st_size, 50_000)
            self.assertEqual(ebook_convert.validate_epub(target), target)
            with ZipFile(target) as archive:
                names = archive.namelist()
                self.assertEqual(archive.read("mimetype"), b"application/epub+zip")
                self.assertIn("META-INF/container.xml", names)
                html = " ".join(
                    archive.read(name).decode("utf-8", errors="ignore")
                    for name in names
                    if name.lower().endswith((".html", ".xhtml", ".htm"))
                )
                text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
                self.assertGreater(len(text), 100_000)
                self.assertIn("Diary", text)
                self.assertIn("Freud", text)
            # A second request reuses the validated derived file.
            again = ebook_convert.convert_to_epub(raw, timeout=120)
            self.assertEqual(again, target)


if __name__ == "__main__":
    unittest.main()
