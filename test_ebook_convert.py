import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

import ebook_convert



def write_sample_lit(folder):
    paragraphs = "".join(f"<p>Line {n} of a made-up story about a lighthouse.</p>" for n in range(2500))
    source = folder / "sample.html"
    source.write_text(f"<html><body><h1>The Paper Lighthouse</h1>{paragraphs}</body></html>", encoding="utf-8")
    target = folder / "sample.lit"
    subprocess.run(
        [ebook_convert.converter_path(), str(source), str(target)],
        check=True, timeout=120, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return target


class EbookConvertTests(unittest.TestCase):
    def test_paths_and_format_detection(self):
        root = Path("downloads")
        self.assertTrue(ebook_convert.needs_conversion(root / "abc.lit"))
        self.assertTrue(ebook_convert.needs_conversion(root / "abc.fb2.zip"))
        self.assertFalse(ebook_convert.needs_conversion(root / "abc.epub"))
        self.assertFalse(ebook_convert.needs_conversion(root / "abc.pdf"))
        self.assertEqual(ebook_convert.converted_path(root / "abc.djvu"), root / "abc.pdf")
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

    @unittest.skipUnless(ebook_convert.converter_path(), "needs Calibre ebook-convert")
    def test_real_lit_conversion_produces_readable_epub(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            raw = write_sample_lit(Path(tmp))
            self.assertEqual(raw.read_bytes()[:8], b"ITOLITLS")
            target = ebook_convert.convert_for_reading(
                raw,
                title="The Paper Lighthouse",
                authors="Nobody, Anna",
                timeout=120,
            )
            self.assertEqual(target, raw.with_suffix(".epub"))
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
                self.assertIn("The Paper Lighthouse", text)
                self.assertIn("Line 2499 of a made-up story", text)
                package = next(name for name in names if name.lower().endswith(".opf"))
                self.assertIn("Nobody", archive.read(package).decode("utf-8"))
            again = ebook_convert.convert_for_reading(raw, timeout=120)
            self.assertEqual(again, target)


if __name__ == "__main__":
    unittest.main()
