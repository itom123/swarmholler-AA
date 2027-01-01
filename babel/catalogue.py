from __future__ import annotations

import contextlib
import os
import re
import time
import unicodedata
from difflib import SequenceMatcher
from urllib.parse import quote

import httpx
from lxml import etree

import metadata_quality

NEEDED = ("title", "authors", "year", "publisher")
EDITION = ("year", "publisher")
OF_THIS_BOOK = ("authors", *EDITION)
WITNESSES = 2
FIRST_ISBN_YEAR = 1967
RESELLER_ISBN = re.compile(r"978(?:0585|1306|1299|128[0-3])")
JUDGED_BY = {"title": "title", "authors": "authors", "year": "year", "isbn": "identifiers"}
SAME_TITLE = 0.9
FOUND_CONFIDENCE = 0.85
BOOK_TYPES = {"book", "monograph", "edited-book", "reference-book"}
AGENT = "library-cataloguer/1.0"
MODS = {"m": "http://www.loc.gov/mods/v3"}
PAUSES = (0, 2, 6)
_COMMON = {"press", "books", "book", "publishing", "publishers", "publisher", "university", "verlag", "editions", "the", "and", "company", "group", "inc", "ltd"}
_NUMBER = r"(\d{1,2}|(?-i:[IVX]{1,6}|[ivx]{1,6})|one|two|three|four|five|six|seven|eight|nine|ten)"
_VOLUME = re.compile(rf"(?i)(?:\b(?:volumes?|vols?|parts?|band|bände|tomes?|tomos?)\b\.?|\bv\.)[\s:\[(]*{_NUMBER}\b")
_VOLUME_AT_END = re.compile(r"\s([IVX]{1,6}|\d{1,2})$")
_COUNTED = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
_PRINTED_ISBN = re.compile(r"(?<![\dA-Z])(?:97[89][\s‐-―-]?)?\d(?:[\s‐-―-]?\d){8}[\s‐-―-]?[\dX](?![\dA-Z])")
_LABEL = re.compile(r"(?:SBN|BOOK NUMBER)[^\d]{0,12}(?:1[03]\b[^\d]{0,6})?$")
_PUBLISHER_LINK = re.compile(r"[A-Z]\.[A-Z]{2,}/$")
_GAP = re.compile(r"[\s‐-―-]")
_PERIOD = re.compile(r"(?i)((?:©|\(c\)|copyright)\s*)?(?<!\d)\d{4}\s*[-‐-―]\s*(?:\d{4}|\d{2})(?!\d)")
SURE_OF_THE_YEAR = 0.7
TONGUES = {
    "eng": "en", "chi": "zh", "zho": "zh", "ger": "de", "deu": "de", "fre": "fr", "fra": "fr", "spa": "es", "ita": "it", "rus": "ru", "jpn": "ja", "kor": "ko", "por": "pt", "dut": "nl", "nld": "nl", "pol": "pl",
    "lat": "la", "grc": "el", "gre": "el", "ell": "el", "swe": "sv", "dan": "da", "nor": "no", "cze": "cs", "ces": "cs", "hun": "hu", "tur": "tr", "ara": "ar", "heb": "he"}
_ROMAN = {"m": 1000, "d": 500, "c": 100, "l": 50, "x": 10, "v": 5, "i": 1}


class Unreachable(Exception):
    pass


def folded(value) -> str:
    text = unicodedata.normalize("NFKD", str(value or "")).lower().replace("&", " and ")
    return " ".join(re.findall(r"\w+", "".join(mark for mark in text if not unicodedata.combining(mark))))


def words(value) -> set[str]:
    return set(folded(value).split())


def valid_isbn(value: str) -> bool:
    if re.fullmatch(r"97[89]\d{10}", value):
        return sum(int(digit) * (3 if index % 2 else 1) for index, digit in enumerate(value)) % 10 == 0
    if re.fullmatch(r"\d{9}[\dX]", value):
        return sum((10 if digit == "X" else int(digit)) * (10 - index) for index, digit in enumerate(value)) % 11 == 0
    return False


def is_marked_as_isbn(number: str, before: str) -> bool:
    if len(re.sub(r"[^\dX]", "", number)) == 13:
        return not before.endswith("/") or bool(_PUBLISHER_LINK.search(before))
    return bool(_LABEL.search(before)) or len(_GAP.split(number)) == 4 and bool(_GAP.match(number[-2]))


def printed_isbns(text: str) -> list[str]:
    found: list[str] = []
    text = text.upper()
    for match in _PRINTED_ISBN.finditer(text):
        value = re.sub(r"[^\dX]", "", match.group())
        if valid_isbn(value) and value not in found and is_marked_as_isbn(match.group(), text[max(0, match.start() - 40):match.start()]):
            found.append(value)
    return found


def roman(token: str) -> int:
    values = [_ROMAN[mark] for mark in token.lower() if mark in _ROMAN]
    return sum(-value if value < following else value for value, following in zip(values, [*values[1:], 0]))


def counted(number: str) -> int:
    word = number.lower()
    return int(word) if word.isdigit() else _COUNTED.index(word) + 1 if word in _COUNTED else roman(word)


def named_volumes(text: str) -> set[int]:
    return {counted(number) for number in _VOLUME.findall(text)}


def volumes(title: str) -> set[int]:
    ends = (_VOLUME_AT_END.search(part.strip()) for part in re.split(r"[:,]", title))
    return named_volumes(title) or {counted(end[1]) for end in ends if end}


def isbn_of_volume(title: str, text: str) -> str | None:
    wanted = volumes(title)
    for match in _PRINTED_ISBN.finditer(text.upper()) if wanted else ():
        value = re.sub(r"[^\dX]", "", match.group())
        after = re.match(r"\s*\(([^)]{1,30})\)", text[match.end():match.end() + 40])
        before = re.search(r"(?i)isbn([^\d\n]{0,12}\d{0,2})\W*$", text[max(0, match.start() - 24):match.start()])
        if valid_isbn(value) and wanted in [named_volumes(label[1]) for label in (after, before) if label]:
            return value
    return None


def roman_years(text: str) -> set[int]:
    years = set()
    for token in re.findall(r"\bm[mdclxvi. ]{2,20}\b", text.lower()):
        years.add(roman(token))
    return years


def year_is_printed(year: int, text: str) -> bool:
    return bool(re.search(rf"(?<!\d){year}(?!\d)", text)) or year in roman_years(text)


def without_periods(text: str) -> str:
    return _PERIOD.sub(lambda found: found[0] if found[1] else " ", text)


def check_against_book(payload: dict, text: str, imprint_text: str) -> dict:
    fixed, confidence = dict(payload), dict(payload.get("confidence") or {})
    on_paper = printed_isbns(text)
    isbn = str(fixed.get("isbn") or "").upper()
    own = printed_isbns(imprint_text)
    if isbn not in (own or on_paper):
        own = own or (on_paper if len(on_paper) == 1 else [])
        fixed["isbn"] = own[0] if own else None
        if fixed["isbn"]:
            confidence["identifiers"] = max(FOUND_CONFIDENCE, confidence.get("identifiers") or 0)
    fixed["isbn"] = isbn_of_volume(full_title(fixed), imprint_text) or fixed["isbn"]
    pages = text if (confidence.get("year") or 0) >= SURE_OF_THE_YEAR else without_periods(text)
    if fixed.get("year") and not year_is_printed(int(fixed["year"]), pages):
        fixed["year"] = None
        confidence["year"] = 0.2
    fixed["confidence"] = confidence
    return fixed


def full_title(entry: dict) -> str:
    return ": ".join(str(entry[part]) for part in ("title", "subtitle") if entry.get(part))


def missing(payload: dict) -> list[str]:
    return [field for field in NEEDED if not payload.get(field)]


def answer_of(url: str, **params) -> httpx.Response | None:
    for pause in PAUSES:
        time.sleep(pause)
        try:
            answer = httpx.get(url, params=params or None, headers={"User-Agent": AGENT}, follow_redirects=True,
                               timeout=float(os.environ.get("BABEL_CATALOGUE_TIMEOUT_SECONDS", "20")))
        except httpx.TransportError:
            continue
        if answer.status_code == 200:
            return answer
        if answer.status_code != 429 and answer.status_code < 500:
            return None
    raise Unreachable(url.split("/")[2])


def ask(url: str, **params):
    answer = answer_of(url, **params)
    return None if answer is None else answer.json()


def page(url: str) -> str | None:
    answer = answer_of(url)
    return None if answer is None else answer.text


def first_year(value) -> int | None:
    found = re.search(r"(?<!\d)(1[4-9]\d\d|20\d\d)(?!\d)", str(value or ""))
    return int(found.group()) if found else None


def last_year(value) -> int | None:
    found = re.findall(r"(?<!\d)(1[4-9]\d\d|20\d\d)(?!\d)", str(value or ""))
    return max(map(int, found), default=None)


def best_isbn(values) -> str | None:
    clean = [re.sub(r"[^\dX]", "", str(value).upper()) for value in values or []]
    good = [value for value in clean if valid_isbn(value) and not RESELLER_ISBN.match(value)]
    return next((value for value in good if len(value) == 13), good[0] if good else None)


def record(source: str, title, subtitle, authors, year, publisher, isbn, pages=None, language=None) -> dict:
    return {"source": source, "title": str(title or "").strip(), "subtitle": str(subtitle or "").strip() or None,
            "authors": [re.sub(r"\s+", " ", str(name)).strip() for name in authors if str(name or "").strip()], "year": year,
            "publisher": str(publisher or "").strip() or None, "isbn": isbn, "pages": pages, "language": language}


def code_of(value) -> str | None:
    return TONGUES.get(str(value or "").rsplit("/", 1)[-1].lower())


def crossref_record(entry: dict) -> dict:
    people = entry.get("author") or entry.get("editor") or []
    names = [" ".join(part for part in (person.get("given"), person.get("family")) if part) for person in people if isinstance(person, dict)]
    dates = next((entry[key]["date-parts"][0] for key in ("published-print", "published", "issued") if (entry.get(key) or {}).get("date-parts")), [None])
    return record("crossref", (entry.get("title") or [""])[0], (entry.get("subtitle") or [None])[0], names, dates[0] if dates else None, entry.get("publisher"), best_isbn(entry.get("ISBN")))


def crossref_books(**params) -> list[dict]:
    answer = ask(os.environ.get("BABEL_CROSSREF_URL", "https://api.crossref.org/works"), **params) or {}
    return [crossref_record(entry) for entry in answer.get("message", {}).get("items", []) if entry.get("type") in BOOK_TYPES]


def open_library() -> str:
    return os.environ.get("BABEL_OPEN_LIBRARY_URL", "https://openlibrary.org").rstrip("/")


def by_isbn(isbn: str) -> list[dict]:
    found = []
    entry = (ask(f"{open_library()}/api/books", bibkeys=f"ISBN:{isbn}", format="json", jscmd="data") or {}).get(f"ISBN:{isbn}")
    if entry:
        found.append(record("open library", entry.get("title"), entry.get("subtitle"), [person.get("name") for person in entry.get("authors") or []],
                            first_year(entry.get("publish_date")), next((house.get("name") for house in entry.get("publishers") or []), None), isbn))
    return found + [{**entry, "isbn": isbn} for entry in crossref_books(filter=f"isbn:{isbn}", rows=3)]


def book_by_printed_isbn(text: str, imprint_text: str) -> dict | None:
    for isbn in printed_isbns(imprint_text)[:3]:
        for entry in by_isbn(isbn):
            if len(folded(entry["title"])) >= 4 and folded(entry["title"]) in folded(text) and entry["authors"]:
                return entry
    return None


def by_title(title: str, authors: list[str]) -> list[dict]:
    found = []
    query = {"title": title, "limit": 4, "fields": "key,title,subtitle,author_name"}
    if authors:
        query["author"] = authors[0]
    for work in (ask(f"{open_library()}/search.json", **query) or {}).get("docs", []):
        names = work.get("author_name") or []
        if not same_work({"title": title, "authors": authors}, record("", work.get("title"), work.get("subtitle"), names, None, None, None)):
            continue
        editions = ask(f"{open_library()}{quote(work['key'])}/editions.json", limit=50) or {}
        for edition in editions.get("entries", []):
            found.append(record("open library", edition.get("title") or work.get("title"), edition.get("subtitle"), names, first_year(edition.get("publish_date")),
                                next(iter(edition.get("publishers") or []), None), best_isbn([*(edition.get("isbn_13") or []), *(edition.get("isbn_10") or [])]), edition.get("number_of_pages"),
                                next((code for tongue in edition.get("languages") or [] if (code := code_of(tongue.get("key")))), None)))
    kinds = ",".join(f"type:{kind}" for kind in sorted(BOOK_TYPES))
    found += crossref_books(**{"query.bibliographic": " ".join([title, *authors[:1]]), "filter": kinds, "rows": 5})
    return found


def congress(title: str, authors: list[str]) -> list[dict]:
    wanted = " ".join(re.findall(r"\w+", title.split(":")[0]))
    if len(wanted) < 4:
        return []
    name = " ".join(sorted(surnames(authors[:1])))
    query = f'dc.title="{wanted}"' + (f' and dc.creator="{name}"' if name else "")
    try:
        answer = httpx.get(
            os.environ.get("BABEL_CONGRESS_URL", "http://lx2.loc.gov:210/LCDB"), headers={"User-Agent": AGENT}, follow_redirects=True, timeout=float(os.environ.get("BABEL_CATALOGUE_TIMEOUT_SECONDS", "20")),
            params={"version": "1.1", "operation": "searchRetrieve", "maximumRecords": 20, "recordSchema": "mods", "query": query})
        root = etree.fromstring(answer.content, etree.XMLParser(resolve_entities=False, no_network=True)) if answer.status_code == 200 else None
    except (httpx.TransportError, etree.XMLSyntaxError):
        return []
    found = []
    for book in root.iterfind(".//m:mods", MODS) if root is not None else ():
        said = lambda path: " ".join(" ".join(node.itertext()) for node in book.iterfind(path, MODS)).split()
        isbn = best_isbn(re.sub(r"\s.*", "", "".join(node.itertext()).strip()) for node in book.iterfind("m:identifier[@type='isbn']", MODS))
        names = [" ".join("".join(node.itertext()).split()) for node in book.iterfind("m:name/m:namePart[1]", MODS)]
        found.append(record(
            "library of congress", " ".join(said("m:titleInfo[1]/m:nonSort") + said("m:titleInfo[1]/m:title")), " ".join(said("m:titleInfo[1]/m:subTitle")), names,
            last_year(" ".join(said("m:originInfo/m:dateIssued"))), " ".join(said("m:originInfo/m:publisher") or said("m:originInfo/m:agent/m:namePart")), isbn,
            language=next((code for tongue in said("m:language/m:languageTerm[@type='code']") if (code := code_of(tongue))), None)))
    return found


def surnames(names) -> set[str]:
    return {folded(name.split(",")[0]).split()[-1] for name in map(str, names or []) if folded(name.split(",")[0])}


def are_named(names, text: str) -> bool:
    page = folded(text)
    return any(f" {name} " in f" {page} " or not name.isascii() and name in page for name in surnames(names))


def same_title(known: dict, other: dict) -> bool:
    ours = {folded(known.get("title")), folded(f"{known.get('title') or ''} {known.get('subtitle') or ''}")} - {""}
    theirs = {folded(other.get("title")), folded(f"{other.get('title') or ''} {other.get('subtitle') or ''}")} - {""}
    return any(SequenceMatcher(None, one, two).ratio() >= SAME_TITLE for one in ours for two in theirs)


def same_work(known: dict, other: dict) -> bool:
    if known.get("authors") and other.get("authors") and not surnames(known["authors"]) & surnames(other["authors"]):
        return False
    return same_title(known, other)


def same_house(one, two) -> bool:
    ours, theirs = words(one) - _COMMON, words(two) - _COMMON
    return bool(ours & theirs) if ours and theirs else folded(one) == folded(two)


def same_edition(known: dict, other: dict) -> bool:
    if known.get("year") and other.get("year") != known["year"]:
        return False
    return not known.get("publisher") or bool(other.get("publisher")) and same_house(known["publisher"], other["publisher"])


def agreed(field: str, values: list):
    if field == "publisher":
        return values[0] if all(same_house(values[0], value) for value in values) else None
    distinct = {" ".join(sorted(surnames(value))) if isinstance(value, list) else folded(value) for value in values}
    return values[0] if len(distinct) == 1 else None


def lacks_isbn(payload: dict) -> bool:
    return not payload.get("isbn") and (payload.get("year") or FIRST_ISBN_YEAR) >= FIRST_ISBN_YEAR


def years_in(filename: str) -> set[int]:
    return {int(year) for year in re.findall(r"(?<!\d)(1[5-9]\d\d|20\d\d)(?!\d)", filename)}


def named_edition(payload: dict, records: list[dict], filename: str) -> list[dict]:
    if payload.get("year"):
        return []
    named, years = words(filename), years_in(filename)
    return [entry for entry in records if entry.get("year") in years and same_edition(payload, entry)
            and (payload.get("publisher") or (words(entry.get("publisher")) - _COMMON) & named)]


def isbn_of_edition(payload: dict, records: list[dict]) -> tuple[str, str] | None:
    if not (lacks_isbn(payload) and payload.get("year") and payload.get("publisher")):
        return None
    found = [(entry["isbn"], entry["source"]) for entry in records if entry.get("isbn") and entry.get("publisher") and same_edition(payload, entry) and volumes(full_title(payload)) == volumes(full_title(entry))]
    return min(found, key=lambda pair: len(pair[0]) != 13) if found else None


def fill(payload: dict, records: list[dict], gaps: list[str], exact: bool) -> tuple[dict, dict[str, str]]:
    fixed, sources = dict(payload), {}
    for field in gaps:
        if fixed.get(field):
            continue
        useful = [entry for entry in records if entry.get(field) and (field not in OF_THIS_BOOK or same_edition(payload, entry))]
        if not exact and field in EDITION and len({entry["source"] for entry in useful}) < WITNESSES:
            continue
        value = agreed(field, [entry[field] for entry in useful]) if useful else None
        if value:
            fixed[field] = value
            sources[field] = useful[0]["source"]
            if field == "title" and useful[0].get("subtitle") and not fixed.get("subtitle"):
                fixed["subtitle"] = useful[0]["subtitle"]
    return fixed, sources


def is_cited(payload: dict) -> bool:
    if not payload.get("isbn") or not payload.get("year") or int(payload["year"]) >= FIRST_ISBN_YEAR:
        return False
    return not any(same_title(payload, entry) for entry in by_isbn(payload["isbn"]))


def complete(payload: dict, last_try: bool = True, filename: str = "") -> tuple[dict, dict[str, str]]:
    if os.environ.get("BABEL_CATALOGUES_ENABLED", "1").lower() in ("0", "false", "no"):
        return payload, {}
    with contextlib.suppress(Unreachable, httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        payload = {**payload, "isbn": None} if is_cited(payload) else payload
    gaps = missing(payload)
    if not (gaps or lacks_isbn(payload)):
        return payload, {}
    fixed, sources = payload, {}
    try:
        for isbn in printed_isbns(filename) if not fixed.get("isbn") else []:
            if any(fixed.get("title") and same_work(fixed, entry) and same_edition(fixed, entry) for entry in by_isbn(isbn)):
                fixed, sources = {**fixed, "isbn": isbn}, {"isbn": "file name"}
                break
        if gaps and fixed.get("isbn"):
            records = [entry for entry in by_isbn(fixed["isbn"]) if not fixed.get("title") or same_title(fixed, entry)]
            fixed, more = fill(fixed, records, gaps, exact=True)
            sources = {**sources, **more}
        if (missing(fixed) or lacks_isbn(fixed)) and fixed.get("title"):
            records = [entry for entry in by_title(fixed["title"], fixed.get("authors") or []) if same_work(fixed, entry)]
            for useful, exact in ((named_edition(fixed, records, filename), True), (records, False)):
                fixed, more = fill(fixed, useful, missing(fixed), exact)
                sources = {**sources, **more}
            found = isbn_of_edition(fixed, records)
            if not found and lacks_isbn(fixed) and fixed.get("year") and fixed.get("publisher"):
                found = isbn_of_edition(fixed, [entry for entry in congress(fixed["title"], fixed.get("authors") or []) if same_work(fixed, entry)])
            if found:
                fixed, sources = {**fixed, "isbn": found[0]}, {**sources, "isbn": found[1]}
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        pass
    except Unreachable:
        if last_try or not missing(fixed):
            return fixed, sources
        raise
    if sources:
        confidence = dict(fixed.get("confidence") or {})
        for field in sources:
            judged = JUDGED_BY.get(field)
            if judged:
                confidence[judged] = max(FOUND_CONFIDENCE, confidence.get(judged) or 0)
        settled = {"no_publication_year_printed", "filename_hint_year_unverified"} if fixed.get("year") else set()
        fixed = {**fixed, "confidence": confidence, "warnings": [code for code in metadata_quality.clean_warnings(fixed.get("warnings")) if code not in settled]}
    return fixed, sources
