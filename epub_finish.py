from __future__ import annotations

import difflib
import json
import posixpath
import re
import sys
import unicodedata
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote, unquote

sys.path.append(str(Path(__file__).resolve().parent))
from epub_pack import MADE_AT, OPS, XHTML, Entry, identity_of, nav, ncx, pack  # noqa: E402

OPF = "http://www.idpf.org/2007/opf"
DC = "http://purl.org/dc/elements/1.1/"
NCX = "http://www.daisy.org/z3986/2005/ncx/"
SVG = "http://www.w3.org/2000/svg"
XLINK = "http://www.w3.org/1999/xlink"
TYPE = f"{{{OPS}}}type"
H = f"{{{XHTML}}}"
BLOCKS = {"p", "div", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6", "li", "td", "th", "dt", "dd", "figcaption", "caption", "pre", "center", "section", "aside", "article", "table", "tr", "tbody", "thead", "ul", "ol", "dl", "figure", "hr", "body", "nav", "header", "footer"}
HEADS = {"h1", "h2", "h3", "h4", "h5", "h6"}
CAN_BE_A_HEAD = {"p", "div", "center"}
FLOATING = {"img", "svg", "image", "object", "video", "audio", "math", "table", "hr"}
LABEL = re.compile(r"(?i)^(?:chapter|part|book|section|act|canto|letter|prologue|epilogue|introduction|preface|foreword|afterword|appendix|conclusion|kapitel|teil|chapitre|partie|capitolo|cap[ií]tulo|глава|часть|第.{1,6}[章节回部])\b.{0,80}$")
LIST_NAME = re.compile(r"(?i)^(?:table of )?contents$|^inhalt(?:sverzeichnis)?$|^table des matières$|^sommaire$|^indice$|^índice$|^содержание$|^оглавление$|^目\s*录$")
RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
PLAIN_CLASS = re.compile(r"^\.([\w-]+)$")
LONGEST_HEAD = 220
FEW_LINKS = 3
MOST_FILE = 64 * 1024 ** 2
NOTE_SIGN = re.compile(r"^[\s\[({]*(?:\d{1,4}|[*†‡§]{1,3})[\s\])}.]*$")
OPENED, CLOSED = re.compile(r"\s*[(\[]\s*$"), re.compile(r"^\s*[)\]]")
WAY_BACK = re.compile(r"(?i)\W*(?:return(?: to text)?|back(?: to text)?|zurück|retour)\W*|[\s\[(]*[↩↑⏎←]\W*")
MADE_NAMES = re.compile(r"(?i)^(?:calibre|mobi-asin|uuid|asin)\b")


def local(element) -> str:
    return element.tag.rpartition("}")[2].lower() if isinstance(element.tag, str) else ""


def words(element) -> str:
    return " ".join("".join(element.itertext()).split())


def pieces(element) -> list[tuple]:
    found = [(element, "text")]
    for one in element:
        found += [*pieces(one), (one, "tail")]
    return found


def bare(text: str) -> str:
    return "".join(mark for mark in unicodedata.normalize("NFKD", text).casefold() if mark.isalnum())


def letters(element) -> str:
    return "".join("".join(element.itertext()).split())


def styles_of(css: str) -> dict[str, dict[str, str]]:
    found: dict[str, dict[str, str]] = {}
    for selectors, rules in RULE.findall(re.sub(r"/\*.*?\*/", "", css, flags=re.S)):
        said = {name.strip().lower(): value.strip().lower() for name, _, value in (rule.partition(":") for rule in rules.split(";")) if value}
        for selector in selectors.split(","):
            if named := PLAIN_CLASS.match(selector.strip()):
                found.setdefault(named[1], {}).update(said)
    return found


def meaning(style: dict[str, str]) -> list[str]:
    found = []
    if style.get("font-style") in ("italic", "oblique"):
        found.append("i")
    if style.get("font-weight") in ("bold", "bolder", "700", "800", "900"):
        found.append("b")
    if style.get("vertical-align") in ("super", "sub"):
        found.append("sup" if style["vertical-align"] == "super" else "sub")
    return found


class Page:
    def __init__(self, name: str, data: bytes):
        self.name, self.root = name, ET.fromstring(data)
        self.body = next((one for one in self.root.iter() if local(one) == "body"), self.root)
        self.kin()

    def kin(self) -> None:
        self.parents = {child: parent for parent in self.root.iter() for child in parent}
        self.order = list(self.body.iter())
        self.at = {element: number for number, element in enumerate(self.order)}
        self.found: list | None = None
        self.ids = {one.get("id") or one.get("name"): one for one in self.order[::-1] if one.get("id") or one.get("name")}

    def is_leaf(self, element) -> bool:
        return local(element) in BLOCKS and not any(local(one) in BLOCKS for one in element.iter() if one is not element)

    def leaves(self) -> list:
        if self.found is None:
            holders = set()
            for one in self.order:
                if local(one) in BLOCKS:
                    above = self.parents.get(one)
                    while above is not None and above not in holders:
                        holders.add(above)
                        above = self.parents.get(above)
            self.found = [one for one in self.order if local(one) in BLOCKS and one not in holders]
        return self.found


class Book:
    def __init__(self, source: Path):
        with zipfile.ZipFile(source) as book:
            self.files = {entry.filename: book.read(entry) for entry in book.infolist() if not entry.is_dir() and entry.file_size <= MOST_FILE}
        box = ET.fromstring(self.files["META-INF/container.xml"])
        self.package = next(one.get("full-path") for one in box.iter() if local(one) == "rootfile")
        self.home = posixpath.dirname(self.package)
        self.opf = ET.fromstring(self.files[self.package])
        self.items = {one.get("id"): one for one in self.opf.iter(f"{{{OPF}}}item")}
        self.spine = [name for one in self.opf.iter(f"{{{OPF}}}itemref") if (item := self.items.get(one.get("idref"))) is not None and (name := self.place(item.get("href", ""))) in self.files]
        self.pages = {name: Page(name, self.files[name]) for name in self.spine}
        self.styles: dict[str, dict[str, str]] = {}
        for name, data in self.files.items():
            if name.lower().endswith(".css"):
                self.styles.update(styles_of(data.decode("utf-8", "replace")))

    def place(self, address: str, base: str = "") -> str:
        return posixpath.normpath(posixpath.join(base or self.home, unquote(address)))

    def between(self, name: str) -> str:
        return quote(posixpath.relpath(name, self.home or "."))

    def goal(self, address: str, base: str) -> tuple[str, str]:
        path, _, mark = address.partition("#")
        return (self.place(path, base) if path else ""), unquote(mark)

    def listed(self) -> list[Entry]:
        for item in self.items.values():
            name = self.place(item.get("href", ""))
            if "nav" in (item.get("properties") or "").split() and name in self.files:
                root = ET.fromstring(self.files[name])
                found = next((one for one in root.iter(f"{H}nav") if "toc" in (one.get(TYPE) or "toc")), None)
                if found is not None and (entries := self.of_list(found, posixpath.dirname(name))):
                    return entries
        for item in self.items.values():
            name = self.place(item.get("href", ""))
            if item.get("media-type") == "application/x-dtbncx+xml" and name in self.files:
                root = ET.fromstring(self.files[name])
                return self.of_points(next((one for one in root.iter(f"{{{NCX}}}navMap")), root), posixpath.dirname(name))
        return []

    def of_list(self, element, base: str) -> list[Entry]:
        found = []
        for row in (one for child in element if local(child) == "ol" for one in child if local(one) == "li"):
            link = next((one for one in row if local(one) == "a" and one.get("href")), None)
            below = self.of_list(row, base)
            if link is None:
                found += below
                continue
            name, mark = self.goal(link.get("href"), base)
            found.append(Entry(words(link), f"{name}#{mark}", below))
        return found

    def of_points(self, element, base: str) -> list[Entry]:
        found = []
        for point in (one for one in element if local(one) == "navpoint"):
            text, content = next(point.iter(f"{{{NCX}}}text"), None), next((one for one in point if local(one) == "content"), None)
            if text is not None and content is not None:
                name, mark = self.goal(content.get("src", ""), base)
                found.append(Entry(words(text), f"{name}#{mark}", self.of_points(point, base)))
        return found

    def of_links(self) -> list[Entry]:
        best: list[Entry] = []
        for page in list(self.pages.values())[:12]:
            links = [one for one in page.order if local(one) == "a" and one.get("href")]
            found, seen = [], set()
            for link in links:
                name, mark = self.goal(link.get("href"), posixpath.dirname(page.name))
                name = name or page.name
                row = link
                while row in page.parents and local(row) not in ("tr", "li", "p", "div", "td", "blockquote", "body"):
                    row = page.parents[row]
                if local(row) == "td":
                    row = page.parents.get(row, row)
                alone = sum(local(one) == "a" and bool(one.get("href")) for one in row.iter()) == 1 and local(row) != "body"
                title = words(row if alone else link)
                if name in self.pages and (name, mark) not in seen and name != page.name and 0 < len(title) <= LONGEST_HEAD and not NOTE_SIGN.match(title):
                    seen.add((name, mark))
                    found.append(Entry(title, f"{name}#{mark}", []))
            linked = sum(len(entry.title) for entry in found)
            if len(found) >= FEW_LINKS and linked > 0.4 * len(words(page.body)) and len(found) > len(best):
                best = found
        return best

    def of_heads(self) -> list[Entry]:
        found = []
        for page in self.pages.values():
            for number, one in enumerate(page.leaves()):
                text = words(one)
                if text and len(text) <= LONGEST_HEAD and (local(one) in ("h1", "h2") or number < 3 and local(one) in CAN_BE_A_HEAD and LABEL.match(text)):
                    if not one.get("id"):
                        one.set("id", f"head-{len(found) + 1}")
                        page.ids[one.get("id")] = one
                    found.append(Entry(text, f"{page.name}#{one.get('id')}", []))
        return found if len(found) > 1 else []

    def crown(self, entries: list[Entry], level: int = 1) -> int:
        count = 0
        for entry in entries:
            name, _, mark = entry.address.partition("#")
            if page := self.pages.get(name):
                count += self.head(page, entry.title, mark, level)
            count += self.crown(entry.entries, level + 1)
        return count

    def head(self, page: Page, title: str, mark: str, level: int) -> bool:
        start = page.ids.get(mark, page.body) if mark else page.body
        leaves = [one for one in page.leaves() if page.at[one] >= page.at.get(start, 0) or start in one.iter()]
        leaves = [one for one in leaves if words(one)][:6]
        wanted = bare(title)
        for number, one in enumerate(leaves[:3]):
            if local(one) in HEADS:
                return True
            text = bare(words(one))
            if not text or not wanted or local(one) not in CAN_BE_A_HEAD or len(words(one)) > LONGEST_HEAD or any(local(part) in FLOATING for part in one.iter()):
                continue
            parts, whole = [one], text
            for more in leaves[number + 1:number + 3]:
                longer = whole + bare(words(more))
                if whole != wanted and wanted.startswith(longer) and local(more) in CAN_BE_A_HEAD and page.parents.get(more) is page.parents.get(one):
                    parts, whole = [*parts, more], longer
            if whole == wanted or len(text) > 5 and (wanted.startswith(whole) or whole.startswith(wanted)) and len(whole) <= 2 * len(wanted) + 40 or difflib.SequenceMatcher(None, whole, wanted).ratio() > 0.8:
                self.raised(page, parts, level)
                return True
        return False

    def raised(self, page: Page, parts: list, level: int) -> None:
        first, parent = parts[0], page.parents[parts[0]]
        first.tag = f"{H}h{min(level, 6)}"
        for more in parts[1:]:
            line = ET.SubElement(first, f"{H}br")
            if more.get("id"):
                line = ET.SubElement(first, f"{H}a", {"id": more.get("id")})
            line.tail = more.text
            first.extend(list(more))
            parent.remove(more)
        for one in list(first.iter()):
            if local(one) == "span" and one.get("class") and not one.get("id") and not meaning(self.styles.get(one.get("class").split()[0], {})):
                del one.attrib["class"]
        if any(local(one) == "span" for one in first.iter()):
            self.unwrap(first)
        page.kin()

    def unwrap(self, element) -> None:
        for one in list(element):
            self.unwrap(one)
        for one in list(element):
            if local(one) == "span" and not one.attrib:
                self.dissolve(element, one)

    @staticmethod
    def dissolve(parent, one) -> None:
        at = list(parent).index(one)

        def say(text: str | None) -> None:
            if text and at:
                parent[at - 1].tail = (parent[at - 1].tail or "") + text
            elif text:
                parent.text = (parent.text or "") + text

        say(one.text)
        inner, tail = list(one), one.tail
        parent.remove(one)
        for number, child in enumerate(inner):
            parent.insert(at + number, child)
        at += len(inner)
        say(tail)

    def speak(self, page: Page) -> None:
        for one in page.order:
            if local(one) != "span" or one.get("style") or not one.get("class"):
                continue
            style = self.styles.get(one.get("class").split()[0], {})
            found = meaning(style)
            rest = {name for name in style if name not in ("font-style", "font-weight", "vertical-align", "line-height", "font-family", "color")}
            if style and not found and rest <= {"text-decoration"} and not one.get("id"):
                del one.attrib["class"]
            if len(found) != 1 or rest - {"font-size"}:
                continue
            one.tag = f"{H}{found[0]}"
            del one.attrib["class"]
        self.unwrap(page.body)
        page.kin()

    def clear(self, page: Page) -> None:
        for one in page.leaves():
            parent = page.parents.get(one)
            if parent is None or local(one) not in ("p", "div") or words(one).strip("\xa0") or any(local(part) in FLOATING for part in one.iter()):
                continue
            names = [part.get("id") for part in one.iter() if part.get("id")]
            siblings = list(parent)
            at = siblings.index(one)
            after = siblings[at + 1] if at + 1 < len(siblings) else None
            if (one.tail or "").strip():
                continue
            is_gap = "\xa0" in "".join(one.itertext()) and at and after is not None and local(after) == "p" and local(siblings[at - 1]) == "p"
            if after is not None and names:
                holder = ET.Element(f"{H}a", {"id": names[0]})
                holder.tail, after.text = after.text, None
                after.insert(0, holder)
            elif names:
                continue
            if len(names) > 1:
                for name in names[1:]:
                    extra = ET.Element(f"{H}a", {"id": name})
                    after.insert(0, extra)
            if is_gap and not after.get("style"):
                after.set("style", "margin-top: 1.4em; text-indent: 0")
            parent.remove(one)
        page.kin()

    def quiet(self, page: Page) -> None:
        for one in page.order[::-1]:
            inner = list(one)
            if local(one) == "blockquote" and len(inner) == 1 and local(inner[0]) == "blockquote" and not (one.text or "").strip() and not (inner[0].tail or "").strip() and one in page.parents:
                deep = inner[0]
                one.text = deep.text
                one.remove(deep)
                one.extend(list(deep))
                if deep.get("id") and not one.get("id"):
                    one.set("id", deep.get("id"))
        page.kin()

    def notes(self) -> int:
        count, goals = 0, {}
        for page in self.pages.values():
            for link in page.order:
                if local(link) == "a" and link.get("href") and NOTE_SIGN.match(words(link) or "-"):
                    name, mark = self.goal(link.get("href"), posixpath.dirname(page.name))
                    goals.setdefault((name or page.name, mark), []).append((page, link))
        for (name, mark), calls in goals.items():
            page = self.pages.get(name)
            goal = page.ids.get(mark) if page and mark else None
            if goal is None or len(calls) != 1:
                continue
            caller, link = calls[0]
            block = goal
            while block in page.parents and not page.is_leaf(block):
                block = page.parents[block]
            if (caller is page and page.at[goal] < caller.at[link]) or not page.is_leaf(block) or not re.match(r"^[\s\[({]*(?:\d{1,4}|[*†‡§]{1,3})", words(block)):
                continue
            link.set(TYPE, "noteref")
            self.without_the_way_back(page, block)
            count += 1
        return count

    @staticmethod
    def without_the_way_back(page: Page, block) -> None:
        for one in list(block.iter()):
            if one is block or local(one) != "a" or not one.get("href") or not WAY_BACK.fullmatch(words(one)):
                continue
            slots = pieces(block)
            start = next(k for k, (part, side) in enumerate(slots) if part is one and side == "text")
            end = next(k for k, (part, side) in enumerate(slots) if part is one and side == "tail")
            before = next(((part, side) for part, side in reversed(slots[:start]) if (getattr(part, side) or "").strip()), None)
            after = next(((part, side) for part, side in slots[end:] if (getattr(part, side) or "").strip()), None)
            opened = before and OPENED.search(getattr(*before))
            closed = after and CLOSED.match(getattr(*after))
            if opened and closed:
                setattr(*before, getattr(*before)[:opened.start()])
                setattr(*after, getattr(*after)[closed.end():])
            for part, side in slots[end:]:
                if local(part) == "br" and side == "text":
                    part.tag, part.text = f"{H}span", " "
                    part.attrib.clear()
                    break
                if (getattr(part, side) or "").strip():
                    break
            one.tag, one.text = f"{H}span", None
            one.attrib.clear()
            for part in list(one):
                one.remove(part)

    def named(self) -> None:
        about = next(self.opf.iter(f"{{{OPF}}}metadata"))
        gone = set()
        main = self.opf.get("unique-identifier")
        for one in list(about):
            text = "".join(one.itertext()).strip()
            is_maker = local(one) == "contributor" and "calibre" in text.lower()
            is_made = local(one) == "identifier" and one.get("id") != main and MADE_NAMES.match(text)
            if is_maker or is_made or "calibre" in f"{one.get('name', '')} {one.get('property', '')}".lower():
                gone.add(f"#{one.get('id')}")
                about.remove(one)
        for one in list(about):
            if one.get("refines") in gone:
                about.remove(one)
        self.opf.attrib.pop("prefix", None)
        for one in about:
            if one.get("property") == "dcterms:modified":
                one.text = MADE_AT
            elif main and one.get("id") == main:
                one.text = identity_of(letters(page.body).encode("utf-8") for page in self.pages.values())
        cover = next((one.get("content") for one in about if one.get("name") == "cover"), None)
        for name, item in self.items.items():
            marks = [mark for mark in (item.get("properties") or "").split() if not mark.startswith("calibre:")]
            if name == cover and (item.get("media-type") or "").startswith("image/") and "cover-image" not in marks:
                marks.append("cover-image")
            if marks:
                item.set("properties", " ".join(marks))
            else:
                item.attrib.pop("properties", None)
        self.language = next(("".join(one.itertext()).strip() for one in about if local(one) == "language"), "")
        self.title = next(("".join(one.itertext()).strip() for one in about if local(one) == "title"), "")

    @staticmethod
    def lighten(page: Page) -> None:
        head = next((one for one in page.root if local(one) == "head"), None)
        for one in list(head) if head is not None else []:
            if local(one) == "link" and "stylesheet" not in (one.get("rel") or "") or local(one) == "meta" and one.get("name") == "generator":
                head.remove(one)

    def list_contents(self, entries: list[Entry]) -> None:
        def moved(some: list[Entry]) -> list[Entry]:
            made = []
            for entry in some:
                name, _, mark = entry.address.partition("#")
                if name in self.pages and entry.title:
                    made.append(Entry(entry.title, self.between(name) + (f"#{quote(mark)}" if mark else ""), moved(entry.entries)))
                else:
                    made += moved(entry.entries)
            return made

        manifest, spine = next(self.opf.iter(f"{{{OPF}}}manifest")), next(self.opf.iter(f"{{{OPF}}}spine"))
        for item in list(manifest):
            name = self.place(item.get("href", ""))
            if item.get("media-type") == "application/x-dtbncx+xml" or "nav" in (item.get("properties") or "").split() and name not in self.pages:
                manifest.remove(item)
                self.files.pop(name, None)
            elif "nav" in (item.get("properties") or "").split():
                item.attrib.pop("properties")
        rows = moved(entries) or [Entry(self.title or "Text", self.between(self.spine[0]), [])]
        identity = next((one.text or "" for one in self.opf.iter(f"{{{DC}}}identifier")), "")
        for name, data, kind, more in (("contents.xhtml", nav(rows, self.language), "application/xhtml+xml", {"properties": "nav"}), ("contents.ncx", ncx(rows, self.title, identity), "application/x-dtbncx+xml", {})):
            ET.SubElement(manifest, f"{{{OPF}}}item", {"id": f"made-{name.replace('.', '-')}", "href": name, "media-type": kind, **more})
            self.files[posixpath.join(self.home, name) if self.home else name] = data.encode("utf-8")
        spine.set("toc", "made-contents-ncx")

    def finish(self) -> dict:
        before = {name: letters(page.body) for name, page in self.pages.items()}
        self.named()
        for page in self.pages.values():
            self.speak(page)
            self.quiet(page)
        entries = self.listed()
        if len(entries) < 2:
            entries = self.of_links() or self.of_heads() or entries
        heads = self.crown(entries)
        for page in self.pages.values():
            self.clear(page)
        for name, page in self.pages.items():
            if letters(page.body) != before[name]:
                raise ValueError(f"the words of {name} changed")
        notes = self.notes()
        for page in self.pages.values():
            self.lighten(page)
            if self.language and not page.root.get("lang"):
                page.root.set("lang", self.language)
                page.root.set("{http://www.w3.org/XML/1998/namespace}lang", self.language)
        self.list_contents(entries)
        for spaces, trees in (({"": XHTML, "epub": OPS, "svg": SVG, "xlink": XLINK}, {name: page.root for name, page in self.pages.items()}), ({"": OPF, "dc": DC}, {self.package: self.opf})):
            for prefix, space in spaces.items():
                ET.register_namespace(prefix, space)
            for name, root in trees.items():
                start = b'<?xml version="1.0" encoding="utf-8"?>\n' + (b"<!DOCTYPE html>\n" if root is not self.opf else b"")
                self.files[name] = start + ET.tostring(root, encoding="utf-8")
        return {"heads": heads, "contents": sum(1 for _ in every(entries)), "notes": notes, "pages": len(self.pages)}

    def write(self, target: Path) -> None:
        pack(target, ((name, data) for name, data in self.files.items() if name != "mimetype"))


def every(entries: list[Entry]):
    for entry in entries:
        yield entry
        yield from every(entry.entries)


def main(source: str, target: str) -> dict:
    book = Book(Path(source))
    done = book.finish()
    book.write(Path(target))
    return {"done": done}


if __name__ == "__main__":
    print(json.dumps(main(*sys.argv[1:3])), flush=True)
