from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Callable, NamedTuple
from urllib.parse import quote

import catalogue
import epub_pack
import imprint
from epub_source import Entry, Epub, split

LEAST_SCORE = 5
MOST_IMPRINT = 6000
FRONT_PAGES, BACK_PAGES = 12, 6
LEAST_BOOK = 5000
LEAST_UNPROVEN = 2000
LEAST_PROVEN = 0.5
MOST_LOOSE = 5000
LEAST_STATED = 20000
LIST_LINKS = 3
OF_THE_SET = re.compile(r"(?i)\s*(?:总目录|總目錄|目\s*[录錄]|版权(?:信息|页)|版權(?:信息|頁)|书名页|書名頁|扉页|扉頁|封面|封底|cover|title(?: page)?|half[- ]title|copyright(?: page)?|(?:table of )?contents|back cover)\s*")
HALF = re.compile(r"(?i)[\s　（(【\[:：,，·.．-]*(?:[上中下]\s*[册冊卷部篇]?|第\s*[\d一二三四五六七八九十]+\s*[册冊卷部]|(?:vol(?:ume|\.)?|part|book)\s*(?:\d+|[ivx]+|one|two|three|four|five))\s*[）)】\]]*\s*$")
A_SET = re.compile(r"(?i)套装|套裝|\bbox(?:ed)?[- ]?set\b|\bbundle\b|\bomnibus\b|\bbooks? in (?:one|1)\b|\b(?:\w+)[- ]book (?:set|collection|bundle)\b")
NUMBER = re.compile(r"(?i)([\d一二三四五六七八九十两兩]+)\s*(?:[册冊本部]|[- ]?(?:books?|novels|volumes)\b)|\b(two|three|four|five|six|seven|eight|nine|ten)[- ](?:books?|novels|volumes)\b")
DIGITS = {**{sign: number for number, sign in enumerate("一二三四五六七八九", 1)}, "两": 2, "兩": 2}
SPELLED = {word: number for number, word in enumerate("two three four five six seven eight nine ten".split(), 2)}
CATALOGUED = re.compile(r"(?:图书在版编目|圖書在版編目)[^\n]{0,20}\s*(?:数据|數據)?\s*[）)]?\s*([^/／\n]{2,80}?)\s*[/／]")
DATA = re.compile(r"(?i)图书在版编目|圖書在版編目|catalogu?ing[- ]in[- ]publication|library of congress|british library catalogu")
LIST_NAME = re.compile(r"(?:返回)?(?:总目录|總目錄)")
BACK_TO_THE_LIST = re.compile(r"返回总目录|返回總目錄")
LINE_TO_THE_LIST = re.compile("<(p|div|h\\d)\\b[^>]*>(?:\\s|<(?!/?(?:p|div|h\\d|img)\\b)[^>]*>)*(?:返回总目录|返回總目錄)(?:\\s|<(?!/?(?:p|div|h\\d|img)\\b)[^>]*>)*</\\1>".encode(), re.S | re.I)
UNMARKED = re.compile(rb"(?is)<(head|style|script)\b.*?</\1\s*>|<[^>]*>|^[^<]*>")
LINKED = re.compile(rb"(<a\b[^>]*?)\s+href\s*=\s*([\"'])(.*?)\2", re.S | re.I)
ADDRESSED = re.compile(rb"(?:src|href|data|poster)\s*=\s*[\"']([^\"']+)[\"']", re.I)
STYLED = re.compile(rb"url\(\s*[\"']?([^\"')]+)|@import\s+[\"']([^\"']+)", re.I)
COUNTED = re.compile(r"\s*[（(【\[]\s*(?:套装|全|共)+\s*[\d一二三四五六七八九十]+\s*[册冊本卷部]\s*[）)】\]]\s*$")
NUMBERED = re.compile(r"^\s*\d{1,2}\s*[.．、]\s*(?=[^\W\d])")
A_PICTURE = re.compile(r"(?i)\.(?:jpe?g|png|webp)$")
MOST_BEFORE_THE_COVER = 100
COVER_PAGES = 4
A_PAGE = re.compile(r"(?i)\.x?html?$")
KEPT_PROPERTIES = {"svg", "mathml", "scripted", "remote-resources", "switch"}


class WordsLost(Exception):
    pass


class Book(NamedTuple):
    title: str
    first: int
    last: int
    isbns: tuple[str, ...]
    catalogued: str


def bare(text: str) -> str:
    return re.sub(r"\s", "", text)


def key(text: str) -> str:
    return re.sub(r"[\W_]", "", text).casefold()


def cores(isbns: tuple[str, ...]) -> set[str]:
    return {isbn[-10:-1] for isbn in isbns}


def number_of(text: str) -> int:
    if text.isdigit():
        return int(text)
    tens, _, ones = text.rpartition("十")
    return (DIGITS.get(tens, 1) * 10 if "十" in text else 0) + DIGITS.get(ones, 0)


def stated(names: list[str]) -> set[int]:
    return {SPELLED[found[2].lower()] if found[2] else number_of(found[1]) for name in names if A_SET.search(name) for found in NUMBER.finditer(name)}


class Reading:
    def __init__(self, names: list[str], read: Callable[[int], str]):
        self.at = {name: number for number, name in enumerate(names)}
        self.count = len(names)
        self.text = lru_cache(maxsize=None)(read)
        self.size = lru_cache(maxsize=None)(lambda place: len(bare(self.text(place))))

    def letters(self, first: int, last: int) -> int:
        return sum(self.size(place) for place in range(first, last))

    def imprint_of(self, first: int, last: int) -> tuple[tuple[str, ...], str]:
        places = range(first, last)
        for place in dict.fromkeys([*places[:FRONT_PAGES], *places[-BACK_PAGES:]]):
            text, is_whole = self.text(place), self.size(place) <= MOST_IMPRINT
            for page in (text,) if is_whole else (text[:MOST_IMPRINT], text[-MOST_IMPRINT:]):
                if not DATA.search(page) and (not is_whole or imprint.score(page) < LEAST_SCORE):
                    continue
                isbns = catalogue.printed_isbns(page)
                named = CATALOGUED.search(page)
                if isbns or named:
                    return tuple(isbns), " ".join(named[1].split()) if named else ""
        return (), ""


def rows_of(contents: list[Entry]) -> list[list[Entry]]:
    found, rows = [], contents
    for _ in range(3):
        if not rows:
            break
        top = min(entry.depth for entry in rows)
        found.append([entry for entry in rows if entry.depth == top])
        if len([entry for entry in found[-1] if not OF_THE_SET.fullmatch(entry.title)]) > 1:
            break
        rows = [entry for entry in rows if entry.depth > top]
    return found


def starts_of(reading: Reading, entries: list[Entry]) -> list[tuple[str, int]] | None:
    found: list[tuple[str, int]] = []
    for entry in entries:
        place = reading.at.get(entry.name)
        if place is None or found and place == found[-1][1]:
            continue
        if found and place < found[-1][1]:
            return None
        found.append((entry.title, place))
    return found


def is_same_work(one: Book, two: Book) -> bool:
    ours, theirs = key(HALF.sub("", one.title)), key(HALF.sub("", two.title))
    return ours == theirs and key(one.title) != key(two.title) and bool(HALF.search(one.title) or HALF.search(two.title)) and (
        bool(re.search(r"[上中下]\s*[册冊卷部篇]?\s*[）)】\]]*\s*$", two.title)) or not one.isbns or not two.isbns or bool(cores(one.isbns) & cores(two.isbns)))


def joined(books: list[Book]) -> list[Book]:
    found: list[Book] = []
    for book in books:
        if found and is_same_work(found[-1], book):
            held = found.pop()
            title = HALF.sub("", held.title).strip() or held.title
            book = Book(title, held.first, book.last, held.isbns or book.isbns, held.catalogued or book.catalogued)
        found.append(book)
    return found


def are_published_apart(books: list[Book]) -> bool:
    proven = [book for book in books if book.isbns or book.catalogued]
    for number, one in enumerate(proven):
        for two in proven[number + 1:]:
            is_apart = not cores(one.isbns) & cores(two.isbns) if one.isbns and two.isbns else False
            if is_apart or one.catalogued and two.catalogued and key(one.catalogued) != key(two.catalogued):
                return True
    return False


def with_the_first(reading: Reading, starts: list[tuple[str, int]]) -> list[tuple[str, int]]:
    place = next((place for title, place in starts if not OF_THE_SET.fullmatch(title)), 0)
    if reading.letters(0, place) <= MOST_LOOSE:
        return starts
    _, catalogued = reading.imprint_of(0, place)
    return [(catalogued, 0), *((title, at) for title, at in starts if at >= place)] if catalogued else starts


def books_in(reading: Reading, starts: list[tuple[str, int]] | None, said: set[int]) -> list[Book]:
    if not starts or len(starts) < 2:
        return []
    starts = with_the_first(reading, starts)
    ends = [*(place for _, place in starts[1:]), reading.count]
    printed = [reading.imprint_of(first, last) for (_, first), last in zip(starts, ends)]
    if not said and sum(bool(isbns or catalogued) for isbns, catalogued in printed) < 2:
        return []
    found: list[Book] = []
    for (title, first), last, (isbns, catalogued) in zip(starts, ends, printed):
        size = reading.letters(first, last)
        is_proven = bool(isbns or catalogued) and size >= LEAST_BOOK
        if is_proven or size >= LEAST_UNPROVEN and (last - first > 2 or size >= LEAST_STATED) and not OF_THE_SET.fullmatch(title):
            found.append(Book(title, first, last, isbns, catalogued))
        elif found and not OF_THE_SET.fullmatch(title):
            found[-1] = found[-1]._replace(last=last)
        elif size > MOST_LOOSE:
            return []
    books = [book._replace(title=NUMBERED.sub("", COUNTED.sub("", book.title)) or book.title) for book in joined(found)]
    if len(books) in said and len({key(book.title) for book in books}) == len(books) > 1 and reading.letters(0, books[0].first) <= MOST_LOOSE and all(reading.letters(book.first, book.last) >= LEAST_STATED for book in books):
        return books
    proven = [book for book in books if book.isbns or book.catalogued]
    if len(books) < 2 or len(proven) < max(2, LEAST_PROVEN * len(books)) or not are_published_apart(books):
        return []
    whole = reading.letters(0, reading.count)
    if sum(reading.letters(book.first, book.last) for book in proven) < LEAST_PROVEN * whole or reading.letters(0, books[0].first) > MOST_LOOSE:
        return []
    return books


def find_in(reading: Reading, contents: list[Entry], names: list[str]) -> list[Book]:
    said = stated(names)
    for entries in rows_of(contents):
        books = books_in(reading, starts_of(reading, entries), said)
        if books:
            return books
    return []


def find(epub: Epub, names: list[str]) -> list[Book]:
    chapters = epub.chapters
    return find_in(Reading(chapters, lambda place: epub.plain_text(chapters[place])), epub.contents, [*names, epub.title])


class Cut:
    def __init__(self, epub: Epub, book: Book):
        self.epub, self.book = epub, book
        self.pages = self.without_the_list(epub.chapters[book.first:book.last])
        self.files: dict[str, bytes] = {}
        self.extra_pages: list[str] = []
        self.gather()

    def links(self, name: str, data: bytes) -> list[str]:
        return [self.place(name, found[3].decode("utf-8", "replace")) for found in LINKED.finditer(data) if not split(found[3].decode("utf-8", "replace")).scheme]

    def place(self, base: str, address: str) -> str:
        found = self.epub.beside(base, address) if split(address).path else base
        return self.epub.real_name(found) or found

    def without_the_list(self, pages: list[str]) -> list[str]:
        pages, others = list(pages), set(self.epub.chapters) - set(pages)
        while len(pages) > 1:
            links = self.links(pages[-1], self.epub.read(pages[-1]))
            words = bare(self.epub.plain_text(pages[-1]))
            is_list = len(links) >= LIST_LINKS and sum(link in others for link in links) > len(links) / 2 and len(words) < LEAST_BOOK
            if not is_list and not LIST_NAME.fullmatch(words):
                break
            pages.pop()
        return pages

    def gather(self) -> None:
        others = set(self.epub.chapters) - set(self.pages)
        waiting = list(self.pages)
        while waiting:
            name = waiting.pop(0)
            if name in self.files or name not in self.epub.names:
                continue
            data = self.files[name] = self.epub.read(name)
            addresses = [found[1] for found in ADDRESSED.finditer(data)] if A_PAGE.search(name) or name.lower().endswith((".svg", ".xml")) else []
            if A_PAGE.search(name) or name.lower().endswith((".css", ".svg")):
                addresses += [found[1] or found[2] for found in STYLED.finditer(data)]
            for address in (found.decode("utf-8", "replace") for found in addresses):
                there = self.place(name, address)
                if split(address).scheme or not split(address).path or there in others or there in self.files:
                    continue
                if there in self.epub.names and A_PAGE.search(there):
                    if there in self.lists():
                        continue
                    self.extra_pages.append(there) if there not in self.extra_pages else None
                waiting.append(there)
        for name in [*self.pages, *self.extra_pages]:
            self.files[name] = self.inside(name, self.files[name])

    def lists(self) -> set[str]:
        return {self.epub.real_name(self.epub.beside(self.epub.package_name, item.get("href"))) for item in self.epub.items.values() if "nav" in (item.get("properties") or "").split()}

    def inside(self, name: str, data: bytes) -> bytes:
        def keep(found: re.Match) -> bytes:
            address = found[3].decode("utf-8", "replace")
            return found[0] if split(address).scheme or self.place(name, address) in self.files else found[1]

        return LINE_TO_THE_LIST.sub(b"", LINKED.sub(keep, data))

    def contents(self) -> list[epub_pack.Entry]:
        kept = [entry for entry in self.epub.contents if entry.name in self.files]
        whole = [entry for entry in kept if key(entry.title) == key(self.book.title)]
        if len(whole) == 1 and whole[0] is kept[0] and len(kept) > 1 and all(entry.depth > kept[0].depth for entry in kept[1:]):
            kept = kept[1:]
        root = epub_pack.Entry("", "", [])
        above = [(-1, root)]
        for entry in kept:
            while above[-1][0] >= entry.depth:
                above.pop()
            made = epub_pack.Entry(entry.title, quote(entry.name) + (f"#{entry.mark}" if entry.mark else ""), [])
            above[-1][1].entries.append(made)
            above.append((entry.depth, made))
        return root.entries or [epub_pack.Entry(self.book.title, quote(self.pages[0]), [])]

    def front_pictures(self) -> list[str]:
        found, letters = [], 0
        for name in self.pages[:COVER_PAGES]:
            at, data = 0, self.files[name]
            for picture in ADDRESSED.finditer(data):
                letters += len(bare(UNMARKED.sub(b" ", data[at:picture.start()] + b">").decode("utf-8", "replace")))
                at = picture.start()
                there = self.place(name, picture[1].decode("utf-8", "replace"))
                if letters <= MOST_BEFORE_THE_COVER and A_PICTURE.search(there) and there in self.files and there not in found:
                    found.append(there)
            letters += len(bare(UNMARKED.sub(b" ", data[at:]).decode("utf-8", "replace")))
        return found

    def write(self, target: Path, cover: str | None = None) -> None:
        epub, names = self.epub, list(self.files)
        known = {epub.real_name(epub.beside(epub.package_name, item.get("href"))): item for item in epub.items.values()}
        about = epub_pack.About(self.book.title, [], epub.language, isbn=next(iter(self.book.isbns), ""))
        identity = epub_pack.identity_of([self.book.title.encode("utf-8"), *(self.files[name] for name in self.pages)])
        entries, free = self.contents(), 0
        while any(f"{stem}{free or ''}{end}" in self.files for stem, end in (("set-contents", ".xhtml"), ("set-contents", ".ncx"), ("package", ".opf"))):
            free += 1
        nav, ncx, package = f"set-contents{free or ''}.xhtml", f"set-contents{free or ''}.ncx", f"package{free or ''}.opf"
        rows = [f'<item id="nav" href="{nav}" media-type="application/xhtml+xml" properties="nav"/>', f'<item id="ncx" href="{ncx}" media-type="application/x-dtbncx+xml"/>']
        for number, name in enumerate(names):
            item = known.get(name)
            kind = (item.get("media-type") if item is not None else None) or epub_pack.KINDS.get(Path(name).suffix.lower()) or ("application/xhtml+xml" if A_PAGE.search(name) else "application/octet-stream")
            marks = [mark for mark in ((item.get("properties") or "") if item is not None else "").split() if mark in KEPT_PROPERTIES] + (["cover-image"] if name == cover else [])
            rows.append(f'<item id="i{number}" href="{epub_pack.said(quote(name))}" media-type="{epub_pack.said(kind)}"' + (f' properties="{" ".join(marks)}"' if marks else "") + "/>")
        order = {name: number for number, name in enumerate(names)}
        spine = "".join(f'<itemref idref="i{order[name]}"/>' for name in self.pages) + "".join(f'<itemref idref="i{order[name]}" linear="no"/>' for name in self.extra_pages)
        way = ' page-progression-direction="rtl"' if epub.right_to_left else ""
        shown = "".join(f'<meta property="{epub_pack.said(meta.get("property"))}">{epub_pack.said(meta.text)}</meta>' for meta in epub.find("meta") if (meta.get("property") or "").startswith("rendition:") and not meta.get("refines") and meta.text)
        shown += f'<meta name="cover" content="i{order[cover]}"/>' if cover else ""
        opf = (
            '<?xml version="1.0" encoding="utf-8"?>\n<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id" prefix="rendition: http://www.idpf.org/vocab/rendition/#">'
            f'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">{epub_pack.metadata(about, identity)}{shown}</metadata>\n<manifest>{"".join(rows)}</manifest>\n<spine toc="ncx"{way}>{spine}</spine></package>\n')
        box = f'<?xml version="1.0"?>\n<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="{package}" media-type="application/oebps-package+xml"/></rootfiles></container>\n'
        epub_pack.pack(target, [
            ("META-INF/container.xml", box.encode()), (package, opf.encode("utf-8")), (nav, epub_pack.nav(entries, epub.language).encode("utf-8")), (ncx, epub_pack.ncx(entries, self.book.title, identity).encode("utf-8")), *self.files.items()])

    def check(self, made: Path) -> None:
        with Epub(made) as book:
            if book.chapters != self.pages or not book.contents:
                raise WordsLost(self.book.title)
            for name in self.pages:
                ours, theirs = (BACK_TO_THE_LIST.sub("", bare(one.plain_text(name))) for one in (book, self.epub))
                if ours != theirs:
                    raise WordsLost(f"{self.book.title}: {name}")
