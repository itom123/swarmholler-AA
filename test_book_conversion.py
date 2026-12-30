from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "babel"))

import djvu_tools  # noqa: E402

DECODER = djvu_tools.home() / djvu_tools.RELEASE

import djvu_pages  # noqa: E402
import ebook_convert  # noqa: E402
import epub_finish  # noqa: E402
import fb2_epub  # noqa: E402

from tools.made_up_books import png  # noqa: E402

XHTML = "{http://www.w3.org/1999/xhtml}"
TYPE = "{http://www.idpf.org/2007/ops}type"
LINE = "The harbour kept its lanterns lit until the tide had turned and the last boat was home."


def in_folder(case: unittest.TestCase) -> Path:
    folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    case.addCleanup(folder.cleanup)
    return Path(folder.name)


def fb2(body: str = "", notes: str = "", encoding: str = "utf-8") -> bytes:
    chapters = "".join(
        f'<section id="c{n}"><title><p>Глава {n}</p><p>Свет</p></title>{"".join(f"<p>{LINE} Маяк {k}.</p>" for k in range(6))}{body if n == 1 else ""}</section>' for n in (1, 2))
    return (
        f'<?xml version="1.0" encoding="{encoding}"?><FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" xmlns:l="http://www.w3.org/1999/xlink">'
        "<description><title-info><author><first-name>Анна</first-name><last-name>Вымышленная</last-name></author><book-title>Бумажный маяк</book-title>"
        '<coverpage><image l:href="#cover.png"/></coverpage><lang>ru</lang></title-info><publish-info><publisher>Никто</publisher><year>2012</year></publish-info></description>'
        f"<body>{chapters}</body>{notes}"
        f'<binary id="cover.png" content-type="image/png">{base64.b64encode(png(60, 90)).decode()}</binary></FictionBook>').encode(encoding)


def pages_of(path: Path) -> dict[str, str]:
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name).decode("utf-8") for name in archive.namelist() if name.endswith((".xhtml", ".html", ".opf", ".ncx"))}


def said(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).strip()


class FromFb2(unittest.TestCase):
    def made(self, data: bytes, name: str = "book.fb2") -> tuple[dict, dict[str, str], Path]:
        folder = in_folder(self)
        source, target = folder / name, folder / "book.epub"
        source.write_bytes(data)
        answer = fb2_epub.main(str(source), str(target))
        return answer, pages_of(target) if target.is_file() else {}, target

    def test_a_book_keeps_its_chapters_cover_and_facts(self):
        answer, pages, target = self.made(fb2())
        self.assertIn("done", answer)
        self.assertEqual(ebook_convert.validate_epub(target), target)
        package = next(text for name, text in pages.items() if name.endswith(".opf"))
        for fact in ("Бумажный маяк", "Анна Вымышленная", "Никто", "2012", ">ru<", "cover-image"):
            self.assertIn(fact, package)
        nav = next(text for name, text in pages.items() if "nav" in name)
        self.assertEqual(re.findall(r"Глава \d", said(nav))[:2], ["Глава 1", "Глава 2"])
        self.assertEqual(sum(text.count("Маяк 5.") for text in pages.values()), 2)
        for name, text in pages.items():
            with self.subTest(page=name):
                ET.fromstring(text)

    def test_a_note_is_a_note_and_not_a_chapter(self):
        call = '<p>Слово<a l:href="#n1" type="note">[1]</a>.</p>'
        notes = '<body name="notes"><title><p>Примечания</p></title><section id="n1"><title><p>1</p></title><p>О маяке.</p></section></body>'
        _, pages, _ = self.made(fb2(call, notes))
        text = "".join(pages.values())
        self.assertEqual((text.count('"noteref"'), len(re.findall(r'epub:type="(?:foot|end)note"', text))), (1, 1))
        self.assertIn("О маяке.", said(text))
        self.assertNotIn("О маяке", "".join(text for name, text in pages.items() if "nav" in name))

    def test_poems_quotations_and_breaks_are_kept(self):
        poem = "<poem><stanza><v>Над морем светает,</v><v>И чайка летит.</v></stanza></poem><cite><p>Гавань открыта.</p></cite><subtitle>* * *</subtitle><p>Дальше.</p>"
        _, pages, _ = self.made(fb2(poem))
        text = "".join(pages.values())
        for sign in ('class="stanza"', "<blockquote", "<hr"):
            self.assertIn(sign, text)
        self.assertNotIn("* * *", text)

    def test_an_old_alphabet_a_packed_book_and_damaged_marks_are_read(self):
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w") as archive:
            archive.writestr("made-up.fb2", fb2())
        damaged = fb2().replace("Маяк 3.".encode(), "Маяк & 3.\x01".encode())
        for name, data in (("book.fb2", fb2(encoding="windows-1251")), ("book.fb2.zip", packed.getvalue()), ("book.fb2", damaged)):
            answer, pages, _ = self.made(data, name)
            with self.subTest(name=name):
                self.assertIn("done", answer)
                self.assertIn("Маяк 5.", "".join(pages.values()))

    def test_the_same_file_makes_the_same_book(self):
        first, second = (hashlib.sha256(self.made(fb2())[2].read_bytes()).hexdigest() for _ in range(2))
        self.assertEqual(first, second)

    def test_what_is_no_book_is_told(self):
        self.assertIn("unreadable", self.made(b"<html><body>no</body></html>")[0])


def rough(folder: Path, chapters: list[str], points: list[tuple[str, str]], css: str = "") -> Path:
    path = folder / "rough.epub"
    names = [f"part{n}.html" for n in range(len(chapters))]
    items = "".join(f'<item id="p{n}" href="{name}" media-type="application/xhtml+xml"/>' for n, name in enumerate(names))
    ncx = "".join(f'<navPoint id="n{n}" playOrder="{n}"><navLabel><text>{title}</text></navLabel><content src="{to}"/></navPoint>' for n, (title, to) in enumerate(points, 1))
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0"><rootfiles><rootfile full-path="content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        archive.writestr("content.opf", (
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            '<dc:identifier id="id">made-up</dc:identifier><dc:title>Tides</dc:title><dc:language>en</dc:language><dc:contributor>calibre (7.6)</dc:contributor></metadata>'
            f'<manifest>{items}<item id="css" href="style.css" media-type="text/css"/><item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/></manifest>'
            f'<spine toc="ncx">{"".join(f"""<itemref idref="p{n}"/>""" for n in range(len(names)))}</spine></package>'))
        archive.writestr("toc.ncx", f'<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><head/><docTitle><text>Tides</text></docTitle><navMap>{ncx}</navMap></ncx>')
        archive.writestr("style.css", css)
        for name, body in zip(names, chapters):
            archive.writestr(name, f'<html xmlns="http://www.w3.org/1999/xhtml"><head><title>x</title><link rel="stylesheet" href="style.css"/></head><body>{body}</body></html>')
    return path


class AfterCalibre(unittest.TestCase):
    def finished(self, chapters: list[str], points=(), css: str = "") -> tuple[dict, dict[str, str], Path]:
        folder = in_folder(self)
        target = folder / "book.epub"
        answer = epub_finish.main(str(rough(folder, chapters, list(points), css)), str(target))
        return answer["done"], pages_of(target), target

    def test_the_contents_make_the_headings(self):
        done, pages, target = self.finished(
            [f'<p class="big" id="a{n}">Chapter {n}</p><p>{LINE}</p><p class="s">{LINE}</p>' for n in (1, 2, 3)],
            [(f"Chapter {n}", f"part{n - 1}.html#a{n}") for n in (1, 2, 3)])
        self.assertEqual((done["heads"], done["contents"]), (3, 3))
        self.assertRegex(pages["part1.html"], r"<h1[^>]*>\s*Chapter 2\s*</h1>")
        self.assertEqual(ebook_convert.validate_epub(target), target)
        self.assertNotIn("calibre", next(text for name, text in pages.items() if name.endswith(".opf")))

    def test_a_style_that_means_something_becomes_a_tag(self):
        _, pages, _ = self.finished([f'<p>{LINE} <span class="i">slow</span> and <span class="b">loud</span>.</p>'] * 2, css=".i {font-style: italic} .b {font-weight: bold}")
        self.assertRegex(pages["part0.html"], r"<(?:em|i)\b[^>]*>slow</")
        self.assertRegex(pages["part0.html"], r"<(?:strong|b)\b[^>]*>loud</")

    def test_a_note_loses_its_way_back_and_nothing_else(self):
        note = '<p id="n1"><span> 1 (</span><a href="part0.html#c1"><span>return</span></a><span>)</span><br/><span> [ Of the Tides, iv. (see above) ]</span></p>'
        done, pages, _ = self.finished([f'<p>{LINE}<a id="c1" href="part1.html#n1">1</a></p>', f"<p>{LINE}</p>{note}"])
        self.assertEqual(done["notes"], 1)
        self.assertIn("noteref", pages["part0.html"])
        self.assertEqual(said(pages["part1.html"]).removeprefix("x ").removeprefix(LINE).split(), "1 [ Of the Tides, iv. (see above) ]".split())
        self.assertNotIn("<br", pages["part1.html"])

    def test_a_link_in_a_note_that_is_no_way_back_stays(self):
        note = '<p id="n1">1. See <a href="part0.html#c1">the harbour</a> (again).</p>'
        _, pages, _ = self.finished([f'<p>{LINE}<a id="c1" href="part1.html#n1">1</a></p>', f"<p>{LINE}</p>{note}"])
        self.assertIn("See the harbour (again).", said(pages["part1.html"]).replace(" (", " ("))

    def test_every_word_stays(self):
        chapter = f"<blockquote><blockquote><p>{LINE}</p></blockquote></blockquote><p>&#160;</p><p>{LINE}<br/>and more</p>"
        _, pages, _ = self.finished([chapter, chapter])
        self.assertEqual(said(pages["part0.html"]).split()[1:], f"{LINE} {LINE} and more".split())


class ToTheReader(unittest.TestCase):
    def test_each_form_becomes_a_form_that_the_reader_opens(self):
        self.assertEqual([ebook_convert.becomes(one) for one in ("mobi", "AZW", ".azw3", "fb2", "fb2.zip", "lit", "djvu", "djv")], ["epub"] * 6 + ["pdf"] * 2)
        self.assertEqual([ebook_convert.becomes(one) for one in ("pdf", "epub", "txt", "", None)], [None] * 5)

    def test_a_damaged_fb2_goes_on_to_calibre(self):
        folder = in_folder(self)
        source = folder / "book.fb2"
        source.write_bytes(b"no book")
        seen = []

        def calibre(source, target, work, **how):
            seen.append(source.name)
            fb2_epub.main(str(good), str(target))

        good = folder / "good.fb2"
        good.write_bytes(fb2())
        with mock.patch.object(ebook_convert, "_calibre", calibre):
            made = ebook_convert.convert(source, folder / "made.epub", folder)
        self.assertEqual((seen, ebook_convert.validate_epub(made)), (["book.fb2"], made))
        self.assertEqual(sorted(one.name for one in folder.iterdir()), ["book.fb2", "good.fb2", "made.epub"])

    def test_a_book_that_cannot_be_finished_stays_as_calibre_made_it(self):
        folder = in_folder(self)
        source, good = folder / "book.mobi", folder / "good.fb2"
        source.write_bytes(b"made-up")
        good.write_bytes(fb2())
        with mock.patch.object(ebook_convert, "_calibre", lambda source, target, work, **how: fb2_epub.main(str(good), str(target))), mock.patch.object(ebook_convert, "_own", side_effect=ebook_convert.EbookConversionError("no")):
            made = ebook_convert.convert(source, folder / "made.epub", folder)
        self.assertEqual(ebook_convert.validate_epub(made), made)

    def test_a_file_that_its_shop_locked_is_told(self):
        folder = in_folder(self)
        source = folder / "book.azw3"
        source.write_bytes(b"made-up")

        def run(command, work, name, timeout, message):
            log = work / "converter.log"
            log.write_text("calibre.ebooks.DRMError: Tides\n", encoding="utf-8")
            return 1, b"", log

        with mock.patch.object(ebook_convert, "converter_path", return_value="convert"), mock.patch.object(ebook_convert, "_run", run), self.assertRaisesRegex(ebook_convert.EbookConversionError, "locked by its shop"):
            ebook_convert.convert(source, folder / "made.epub", folder)

    def test_a_missing_tool_is_not_a_damaged_book(self):
        folder = in_folder(self)
        for name, change in (("book.mobi", mock.patch.object(ebook_convert, "converter_path", return_value=None)), ("book.djvu", mock.patch.object(djvu_tools, "install", side_effect=djvu_tools.Unavailable("no")))):
            source = folder / name
            source.write_bytes(b"made-up")
            with self.subTest(name=name), change, self.assertRaises(ebook_convert.ConverterMissing):
                ebook_convert.convert(source, folder / "made", folder)

    def test_a_pdf_must_be_whole(self):
        path = in_folder(self) / "made.pdf"
        for data, is_whole in ((b"%PDF-1.7 made-up %%EOF", True), (b"%PDF-1.7 made-up", False), (b"made-up %%EOF", False)):
            path.write_bytes(data)
            with self.subTest(data=data):
                if is_whole:
                    self.assertEqual(ebook_convert.validate_pdf(path), path)
                else:
                    self.assertRaises(ebook_convert.EbookConversionError, ebook_convert.validate_pdf, path)


class DecoderPackages(unittest.TestCase):
    def setUp(self):
        for change in (mock.patch.object(djvu_tools.sys, "platform", "win32"), mock.patch.dict("os.environ", {"BABEL_DJVU": "1"})):
            change.start()
            self.addCleanup(change.stop)
        self.folder = in_folder(self) / "djvu"

    def packages(self, names=("one.dll",)):
        from compression import zstd

        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w") as archive:
            for name in (*[f"ucrt64/bin/{one}" for one in names], "ucrt64/share/licenses/made-up/COPYING", "ucrt64/bin/other.exe"):
                entry = tarfile.TarInfo(name)
                entry.size = 4
                archive.addfile(entry, io.BytesIO(b"made"))
        packed = zstd.compress(raw.getvalue())
        return packed, (djvu_tools.Part("one.pkg", hashlib.sha256(packed).hexdigest(), ("one.dll",)),)

    def test_only_the_wanted_files_are_kept_and_the_packages_come_once(self):
        packed, parts = self.packages()
        (self.folder / "an-older-one").mkdir(parents=True)
        get = mock.Mock(return_value=packed)
        with mock.patch.object(djvu_tools, "PARTS", parts):
            ready = djvu_tools.install(self.folder, get)
            self.assertEqual(djvu_tools.install(self.folder, get), ready)
        self.assertEqual(sorted(one.relative_to(ready).as_posix() for one in ready.rglob("*") if one.is_file()), ["licences/made-up/COPYING", "one.dll"])
        self.assertEqual(([one.name for one in self.folder.iterdir()], get.call_count), ([ready.name], 1))

    def test_a_package_that_is_wrong_missing_or_not_whole_is_refused(self):
        packed, parts = self.packages(())
        for name, get in (("changed", mock.Mock(return_value=b"changed")), ("away", mock.Mock(side_effect=OSError)), ("not whole", mock.Mock(return_value=packed))):
            with self.subTest(name), mock.patch.object(djvu_tools, "PARTS", parts), self.assertRaises(djvu_tools.Unavailable):
                djvu_tools.install(self.folder, get)
            self.assertEqual(list(self.folder.iterdir()), [])

    def test_it_can_be_turned_off(self):
        with mock.patch.dict("os.environ", {"BABEL_DJVU": "0"}), self.assertRaises(djvu_tools.Unavailable):
            djvu_tools.install(self.folder, mock.Mock(side_effect=AssertionError))


def chunk(name: bytes, data: bytes) -> bytes:
    return name + struct.pack(">I", len(data)) + data + b"\0" * (len(data) % 2)


def zone(kind: int, x: int, y: int, wide: int, high: int, length: int, inner: list[bytes]) -> bytes:
    return bytes([kind]) + struct.pack(">5H", x + 0x8000, y + 0x8000, wide + 0x8000, high + 0x8000, 0x8000) + length.to_bytes(3, "big") + len(inner).to_bytes(3, "big") + b"".join(inner)


def djvu(word: str = "Harbour") -> bytes:
    from PIL import Image, ImageDraw

    picture, raw = Image.new("RGB", (600, 800), (240, 235, 220)), io.BytesIO()
    ImageDraw.Draw(picture).rectangle((100, 100, 400, 160), fill=(20, 30, 60))
    picture.save(raw, "JPEG", quality=90)
    text = word.encode()
    layer = len(text).to_bytes(3, "big") + text + b"\x01" + zone(1, 0, 0, 600, 800, len(text), [zone(6, 100, 640, 300, 60, len(text), [])])
    page = chunk(b"INFO", struct.pack(">HHBB", 600, 800, 24, 0) + struct.pack("<H", 100) + bytes([22, 1])) + chunk(b"BGjp", raw.getvalue()) + chunk(b"TXTa", layer)
    return b"AT&T" + chunk(b"FORM", b"DJVU" + page)


class FromDjvu(unittest.TestCase):
    def test_the_answers_of_the_decoder_are_read(self):
        self.assertEqual(djvu_pages.parsed(b'(page 0 0 60 80 (word 1 2 -3 4 "a \\"b\\" \\303\\251"))'), ["page", 0, 0, 60, 80, ["word", 1, 2, -3, 4, 'a "b" é']])
        self.assertIsNone(djvu_pages.parsed(b""))

    def test_words_links_and_facts(self):
        zones = djvu_pages.parsed(b'(page 0 0 600 800 (line 10 700 300 720 (word 10 700 90 720 "two") (word 100 700 300 720 "words")) (line 10 600 300 620 "a whole line"))')
        self.assertEqual([one.text for one in djvu_pages.words_of(zones, 800)], ["two ", "words ", "a whole line "])
        notes = djvu_pages.parsed(b'((maparea "#5" "" (rect 1 2 30 40)) (maparea (url "https://example.invalid" "_blank") "" (poly 1 2 9 2 9 8)) (maparea "" "" (rect 1 2 3 4)) (background #fff))')
        self.assertEqual(djvu_pages.links_of(notes), [("#5", (1, 2, 31, 42)), ("https://example.invalid", (1, 2, 9, 8))])
        book = mock.Mock(count=9)
        places = {"p0007.djvu": 6}
        self.assertEqual([djvu_pages.target_of(one, book, places, 3) for one in ("#5", "#+2", "#-1", "#p0007.djvu", "#99", "javascript:x")], [4, 5, 2, 6, None, None])
        self.assertEqual(djvu_pages.facts_of(djvu_pages.parsed(b'((metadata (Title " Tides ") (year "1911")))')), {"title": "Tides", "year": "1911"})

    def test_the_names_of_files_are_not_the_names_of_pages(self):
        self.assertIsNone(djvu_pages.printed_names([(f"p{n}.djvu", f"scan{n}.tif") for n in range(9)]))
        self.assertEqual(djvu_pages.printed_names([(f"p{n}.djvu", str(n)) for n in range(4)]), ["0", "1", "2", "3"])

    @unittest.skipUnless(DECODER.is_dir(), "needs the DjVu decoder")
    def test_a_real_page_becomes_a_page_with_its_words(self):
        from pypdf import PdfReader

        folder = in_folder(self)
        source, target = folder / "маяк.djvu", folder / "made.pdf"
        source.write_bytes(djvu())
        run = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "babel" / "djvu_pages.py"), str(DECODER), str(source), str(target)], capture_output=True, timeout=60)
        answer = json.loads(run.stdout.splitlines()[-1])
        self.assertEqual((answer["done"]["pages"], answer["done"]["broken"]), (1, []), run.stderr)
        page = PdfReader(target).pages[0]
        self.assertEqual((page.extract_text().strip(), [round(float(one)) for one in page.mediabox[2:]]), ("Harbour", [432, 576]))

    @unittest.skipUnless(DECODER.is_dir(), "needs the DjVu decoder")
    def test_a_damaged_file_is_told(self):
        folder = in_folder(self)
        source = folder / "book.djvu"
        source.write_bytes(b"AT&TFORM made-up")
        run = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "babel" / "djvu_pages.py"), str(DECODER), str(source), str(folder / "made.pdf")], capture_output=True, timeout=60)
        self.assertIn("unreadable", json.loads(run.stdout.splitlines()[-1]))


if __name__ == "__main__":
    unittest.main()
