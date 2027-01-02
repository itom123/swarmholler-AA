from __future__ import annotations

import functools
import math
import re
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable
from concurrent.futures import Future, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from importlib import import_module
from pathlib import Path
from typing import Any, NamedTuple

import archive_map
import byteoffset_index
from book_names import EAST, HANGUL, SMALL_WORDS, YEAR, companion_of, main_title, names_in, plain, said_once, tongue_of, volume_of, words_in
import federation as fed
import releases
import retrieval
from gather_manifests import CACHE

MOST_WORDINGS, MOST_WORKS, MOST_EDITIONS, ENOUGH_READY = 6, 30, 12, 2
ROWS, ROWS_BY_TITLE, MOST_MORE = 200, 400, 40
TOLD_BY_OTHERS = ("title", "author", "year", "lang", "format", "md5", "doi", "filesize", "content_type")
MD5 = re.compile(r"[0-9a-f]{32}")
SEARCH_SECONDS, ALL_SECONDS, LEAST_CHECK_SECONDS, LATE_SECONDS = 2.5, 3.2, 1.0, 0.5
LANES, CHECK_LANES, AT_ONCE, WAIT_SECONDS = 4, 8, 4, 10.0
READY_SEEDS, OLD_DAYS, OLD_SHARE = 5, 21, 0.6
BOOKS = ("native", "books", "libgen", "zlib3")
READABLE = {"pdf": 0, "epub": 1, "mobi": 3, "azw3": 3, "azw": 3, "fb2": 3, "fb2.zip": 3, "lit": 3, "djvu": 4, "djv": 4, "txt": 5}
DIGITAL_YEAR, LARGE_PDF = 2005, 80 * 1024 ** 2
KEPT_SIZES = 50_000
FIRST_WEIGHT, PHRASE, ONE_WORD = 1.4, 0.6, 0.4
PACKAGE_BYTES = 64 * 1024 ** 2
MOST_KEPT, MOST_LOOKED = 6, 120
READY, UNCERTAIN, NOT_AVAILABLE = "ready", "uncertain", "not_available"
STATES = (READY, UNCERTAIN, NOT_AVAILABLE)
JOINED = re.compile(rf"([{HANGUL}]{{2}})(?=[{HANGUL}]{{2}})")
ARTICLES = ("journal_article",)
NOT_BOOKS = ("journal_article", "magazine", "standards_document", "musical_score")


class Busy(Exception):
    pass


class Asked(NamedTuple):
    wordings: tuple[str, ...]
    author: str = ""
    kind: str = "book"
    languages: tuple[str, ...] = ()
    from_year: int = 0
    to_year: int = 0
    limit: int = 12
    more: tuple[tuple[tuple[str, Any], ...], ...] = ()


_places = threading.BoundedSemaphore(AT_ONCE)


def telling(wording: str) -> tuple[str, ...]:
    words = words_in(wording)
    return tuple(word for word in words if word.rstrip("*") not in SMALL_WORDS) or words


def asked_from(said: dict[str, Any]) -> Asked:
    def text(value: Any, most: int) -> str:
        return " ".join(str(value or "").split())[:most]

    def year(value: Any) -> int:
        return value if isinstance(value, int) and not isinstance(value, bool) and 1000 <= value <= 2100 else 0

    given = said.get("words") if isinstance(said.get("words"), list) else []
    wordings = tuple(dict.fromkeys(one for one in (text(each, 200) for each in given) if words_in(one)))[:MOST_WORDINGS]
    author = text(said.get("author"), 120)
    if not wordings and not words_in(author):
        raise ValueError("Name words or an author.")
    more = said.get("more") if isinstance(said.get("more"), list) else []
    languages = said.get("languages") if isinstance(said.get("languages"), list) else []
    limit = said.get("limit")
    return Asked(
        wordings, author, "article" if said.get("kind") == "article" else "book", tuple(tongue for one in languages[:6] if (tongue := tongue_of(text(one, 20)))),
        year(said.get("from_year")), year(said.get("to_year")), max(1, min(MOST_WORKS, limit)) if isinstance(limit, int) and not isinstance(limit, bool) else 12,
        tuple(row for one in more[:MOST_MORE] if (row := row_from(one))))


def row_from(said: Any) -> tuple[tuple[str, Any], ...]:
    if not isinstance(said, dict) or not isinstance(said.get("title"), str) or not MD5.fullmatch(str(said.get("md5") or "")) and not said.get("doi"):
        return ()
    return tuple((name, value[:400] if isinstance(value, str) else value) for name in TOLD_BY_OTHERS if isinstance(value := said.get(name), (str, int)) and not isinstance(value, bool))


def forms_of(wording: str) -> list[str]:
    cut = JOINED.sub(r"\1 ", wording)
    return [wording] if cut == wording else [wording, cut]


def searches_for(asked: Asked, book_search: Callable) -> list[tuple[str, Callable[[], list[dict]]]]:
    def search_of(name: str) -> Callable:
        return book_search if name == "books" else import_module(fed.LOCAL[name]).search

    names = [name for name in (*BOOKS, *(("arxiv",) if asked.kind == "article" else ())) if name in fed.installed()]
    made = []
    for name in names:
        search = search_of(name)
        for wording in asked.wordings or ("",):
            for form in forms_of(wording):
                words = " ".join(telling(form))
                made.append((name, functools.partial(search, words, "", asked.author, 0, ROWS)))
                if words and not asked.author and name == "native":
                    made.append((name, functools.partial(search, "", words, "", 0, ROWS_BY_TITLE)))
    return made


def languages_of(row: dict) -> frozenset[str]:
    return frozenset(tongue for part in re.split(r"[,;]", str(row.get("lang") or "")) if (tongue := tongue_of(part)))


def year_of(row: dict) -> int:
    found = YEAR.search(str(row.get("year") or ""))
    return int(found[1]) if found else 0


def size_of(row: dict) -> int:
    for name in ("filesize", "filesize_reported", "bytes", "size"):
        value = row.get(name)
        if isinstance(value, int) and value > 0:
            return value
    return 0


class Work:
    def __init__(self, row: dict):
        self.rows = [row]
        self.names, self.tongues = names_in(row.get("author") or ""), languages_of(row)
        self.points, self.found_by, self.share = 0.0, [], 0.0
        self.is_article = False

    def is_the_same(self, row: dict) -> bool:
        names, tongues = names_in(row.get("author") or ""), languages_of(row)
        return (not names or not self.names or bool(names & self.names)) and (not tongues or not self.tongues or bool(tongues & self.tongues))

    def is_the_same_as(self, other: Work) -> bool:
        return bool(self.names & other.names) and (not self.tongues or not other.tongues or bool(self.tongues & other.tongues))

    def add(self, row: dict) -> None:
        self.rows.append(row)
        self.names |= names_in(row.get("author") or "")
        self.tongues |= languages_of(row)

    @property
    def title(self) -> str:
        often = Counter(" ".join(str(row["title"]).split()) for row in self.rows)
        return max(often, key=lambda title: (not title.isupper(), often[title], -abs(len(words_in(title)) - 8)))

    @property
    def author(self) -> str:
        often = Counter(said_once(str(row.get("author") or "").strip()) for row in self.rows)
        often.pop("", None)
        return max(often, key=lambda name: (often[name], -len(name))) if often else ""

    def copies(self) -> int:
        return len({row.get("md5") or row.get("source_id") for row in self.rows})


def key_of(row: dict) -> tuple[str, str]:
    title = str(row["title"])
    return main_title(title, str(row.get("author") or "")), " ".join(filter(None, (volume_of(title), companion_of(title))))


def works_of(rows: Iterable[dict]) -> list[Work]:
    found: dict[tuple[str, str], list[Work]] = {}
    seen: set[str] = set()
    for row in sorted(rows, key=lambda row: not row.get("author")):
        name = f"copies:{row['key']}" if row.get("source") == "manycopies" else row.get("md5") or str(row.get("source_id") or row.get("doi"))
        if name in seen or not str(row.get("title") or "").strip():
            continue
        seen.add(name)
        together = found.setdefault(key_of(row), [])
        if same := next((work for work in together if work.is_the_same(row)), None):
            same.add(row)
        else:
            together.append(Work(row))
    return joined([(key, work) for key, works in found.items() for work in works])


def joined(works: list[tuple[tuple[str, str], Work]]) -> list[Work]:
    by_name: dict[str, list[tuple[tuple[str, str], Work, frozenset[str]]]] = {}
    for key, work in works:
        if work.names and len(work.rows) > 1:
            vocabulary = frozenset(word for row in work.rows for word in words_in(f"{row['title']} {row.get('author') or ''}"))
            for name in work.names:
                by_name.setdefault(name, []).append((key, work, vocabulary))
    left = []
    for key, work in works:
        words = [word for word in words_in(work.title) if not YEAR.fullmatch(word)]
        larger = next((
            other for name in work.names for (main, volume), other, vocabulary in by_name.get(name, ())
            if other is not work and len(other.rows) > len(work.rows) and volume == key[1] and len(work.rows) < 3 and words and vocabulary.issuperset(words)
            and frozenset(main.split()).issubset(words) and work.is_the_same_as(other)), None)
        if larger:
            for row in work.rows:
                larger.add(row)
        else:
            left.append(work)
    return left


def stands_in(word: str, words: frozenset[str], whole: str) -> bool:
    stem = word.rstrip("*")
    if EAST.search(stem):
        return stem in whole
    if stem in words or word.endswith("*") and any(one.startswith(stem) for one in words):
        return True
    return len(stem) > 3 and (stem + "s" in words or stem.removesuffix("s") in words)


def share_in(wording: tuple[str, ...], text: str) -> float:
    words, whole = frozenset(words_in(text)), plain(text).replace(" ", "")
    return sum(stands_in(word, words, whole) for word in wording) / len(wording)


def rate(work: Work, asked: Asked) -> None:
    title, author = work.title, work.author
    line = " ".join(words_in(title))
    best = 0.0
    for wording in asked.wordings:
        words, weight = telling(wording), FIRST_WEIGHT if wording == asked.wordings[0] else 1.0
        by_name = share_in(words, author) == 1
        share = share_in(words, f"{title} {author}") if share_in(words, title) else 0.0
        share = max(share, 0.6 if by_name else 0.0)
        work.points += weight * share ** 2
        if share == 1 or by_name:
            work.found_by.append(wording)
        if f" {' '.join(words_in(wording))} " in f" {line} " or EAST.search(wording) and share == 1 and not by_name:
            best = max(best, weight * (PHRASE if len(words) > 1 or EAST.search(wording) else ONE_WORD))
        work.share = max(work.share, share)
    if not asked.wordings:
        work.share = share_in(telling(asked.author), author)
        work.points += work.share
        work.found_by.append(asked.author)
    kinds = [str(row.get("content_type") or "") for row in work.rows]
    is_article = sum(kind in ARTICLES for kind in kinds) > len(kinds) / 2 or all(str(row.get("source_id") or "").startswith("arxiv:") or row.get("kind") == "article" for row in work.rows)
    years = [year for row in work.rows if (year := year_of(row))]
    work.points += best + min(0.9, 0.15 * math.log2(work.copies()))
    work.points += 0.5 if is_article == (asked.kind == "article") else 0.0
    work.points += 0.4 if asked.languages and work.tongues & frozenset(asked.languages) else 0.0
    work.points += 0.4 if (asked.from_year or asked.to_year) and any((asked.from_year or 0) <= year <= (asked.to_year or 9999) for year in years) else 0.0
    work.points -= 0.02 * max(0, len(words_in(title)) - 14)
    work.points -= 0.8 if any(sign not in plain(" ".join(asked.wordings)) for sign in fed.COMPANION.findall(plain(title))) else 0.0
    work.is_article = is_article


def beside(works: list[Work], asked: Asked) -> set[int]:
    rows = [{"record_id": number, "title": work.title, "author": work.author} for number, work in enumerate(works)]
    return fed.companions(rows, [word for wording in asked.wordings for word in words_in(wording)])


def ranked(works: list[Work], asked: Asked) -> list[Work]:
    for work in works:
        rate(work, asked)
    works = [work for work in works if work.share >= 0.5 and not (asked.kind == "book" and all(row.get("content_type") in NOT_BOOKS for row in work.rows))]
    works.sort(key=lambda work: (-work.points, len(work.title)))
    first = works[:200]
    later = beside(first, asked)
    return [work for number, work in enumerate(first) if number not in later] + [work for number, work in enumerate(first) if number in later] + works[200:]


def choice(row: dict, work: Work, asked: Asked) -> tuple:
    sizes = sorted(size for each in work.rows if (size := size_of(each)))
    usual, size, year = sizes[len(sizes) // 2] if sizes else 0, size_of(row), year_of(row)
    form = READABLE.get(str(row.get("format") or "").lower(), 9)
    if form == 0 and (year and year < DIGITAL_YEAR or size > LARGE_PDF):
        form = 2
    return (
        bool(asked.languages) and not languages_of(row) & frozenset(asked.languages),
        form == 9, bool(usual) and size > 10 * usual, bool(usual) and 0 < size < usual / 20, not year, form, -year)


def seeds_of(place: str) -> tuple[int, dict]:
    meta = archive_map.release_meta(place) or {}
    seeds = int(meta.get("seeders") or 0)
    try:
        seen = datetime.fromisoformat(str(meta.get("stats_scraped_at"))).replace(tzinfo=timezone.utc)
        is_old = (datetime.now(timezone.utc) - seen).days > OLD_DAYS
    except ValueError:
        is_old = True
    return int(seeds * OLD_SHARE) if is_old else seeds, meta


def manifest_here(way: dict) -> Path | None:
    for path in (CACHE / f"{way['btih']}.torrent", releases.INVENTORY.parent / Path(str(way.get("name") or "x")).name):
        if path.is_file():
            return path
    return None


_clear_sizes: dict[tuple[str, str, str], int] = {}


def clear_size(way: dict) -> int:
    if (way.get("archive_index") or way.get("byteoffset")) and way.get("size"):
        return int(way["size"])
    key = str(way.get("md5")), way["btih"], str(way.get("source_id"))
    if key not in _clear_sizes:
        path = manifest_here(way)
        if path is None:
            return 0
        try:
            size = retrieval.select(path, way)[1]
        except ValueError:
            size = -1
        except Exception:
            return 0
        if len(_clear_sizes) >= KEPT_SIZES:
            _clear_sizes.clear()
        _clear_sizes[key] = size
    return _clear_sizes[key]


def load_of(way: dict) -> int:
    return byteoffset_index.load(str(way["md5"]), hint=int(way.get("size") or 0)) if way.get("byteoffset") else 0


def hoped_seeds(row: dict) -> int:
    places = [str(row["btih"]).lower()] if row.get("btih") else []
    for path in row.get("torrent_paths") or []:
        name = str(path.get("torrent_path") or "")
        if name and not path.get("file_level2") and (release := releases.ref(name) or releases.ref(name.rsplit("/", 1)[-1])):
            places.append(release["btih"])
    return max((seeds_of(place)[0] for place in places), default=0)


class Edition:
    def __init__(self, row: dict, order: tuple, book_search: Callable, known: dict[str, list[dict]]):
        self.order, form = order, str(row.get("format") or "").lower()
        isbns = [str(one) for one in row.get("isbns") or []][:4]
        self.said: dict[str, Any] = {
            "title": row.get("title") or "", "year": year_of(row) or None, "format": form, "size": size_of(row), "language": ",".join(sorted(languages_of(row))), "md5": str(row.get("md5") or ""),
            **({"isbns": isbns} if isbns else {}), **({"doi": row["doi"]} if row.get("doi") else {})}
        self.ways: list[tuple[int, dict]] = []
        self.set(NOT_AVAILABLE, "no_way")
        if form and form not in READABLE:
            self.set(NOT_AVAILABLE, "format")
        elif row.get("source") == "manycopies":
            self.set(READY, "", {"mode": "manycopies", "kind": row["kind"], "key": row["key"]})
        elif str(row.get("source_id") or "").startswith("arxiv:"):
            self.set(READY, "", {"mode": "open", "doi": f"10.48550/arxiv.{row['source_id'].removeprefix('arxiv:')}"})
        elif self.said["md5"]:
            self.look_for_ways(fed.sources(book_search, self.said["md5"], native_cache=known))
        if self.state == NOT_AVAILABLE and self.said["reason"] != "format" and not self.ways and row.get("doi"):
            self.set(UNCERTAIN, "open_paper", {"mode": "open", "doi": str(row["doi"])})

    def set(self, state: str, reason: str, way: dict | None = None, place: str = "", seeds: int = 0) -> None:
        self.state = state
        self.said |= {"state": state, "reason": reason, "way": way, "place": place, "seeds": seeds}

    def look_for_ways(self, found: list[dict]) -> None:
        for way in found:
            seeds, meta = seeds_of(way["btih"])
            if seeds and not meta.get("partially_broken"):
                self.ways.append((seeds, way))
            else:
                self.set(NOT_AVAILABLE, "no_seeds")

    def most_seeds(self) -> int:
        return max((seeds for seeds, _ in self.ways), default=0)

    def prove(self, least: int) -> None:
        loads = {id(way): load_of(way) for _, way in self.ways}
        self.ways.sort(key=lambda pair: (pair[0] < least, loads[id(pair[1])] if pair[0] >= least else 0, -pair[0]))
        for seeds, way in self.ways[:2]:
            size = clear_size(way)
            if size < 0:
                if self.state == NOT_AVAILABLE:
                    self.said["reason"] = "not_clear"
                continue
            own = self.said["size"]
            is_package = bool(own) and size > max(PACKAGE_BYTES, 3 * own)
            self.said |= {"size": own or size, **({"package": size} if is_package else {}), **({"load": load} if (load := loads[id(way)]) else {})}
            state, reason = (READY, "") if size and seeds >= least and not is_package else (UNCERTAIN, "package" if is_package else "few_seeds" if size else "not_checked")
            self.set(state, reason, {"mode": "file", "md5": self.said["md5"], "id": str(way["source_id"]), "name": str(way.get("name") or "")}, way["btih"], seeds)
            return
        self.ways = []

    def rank(self) -> tuple:
        return STATES.index(self.state), self.order


def editions_of(work: Work, asked: Asked, book_search: Callable, known: dict[str, list[dict]], until: float, least: int) -> list[dict]:
    hopes = {id(row): hoped_seeds(row) >= least for row in work.rows[:MOST_LOOKED]}
    rows = sorted(work.rows, key=lambda row: (row.get("source") != "manycopies", str(row.get("format") or "").lower() not in READABLE, not hopes.get(id(row)), *choice(row, work, asked)))[:MOST_EDITIONS]
    found = []
    for row in rows:
        if time.monotonic() > until:
            break
        found.append(Edition(row, choice(row, work, asked), book_search, known))
    with_ways = [edition for edition in found if edition.ways]
    enough = [edition for edition in with_ways if edition.most_seeds() >= least]
    for edition in [*enough, *sorted((one for one in with_ways if one not in enough), key=lambda one: (-one.most_seeds(), one.order))]:
        is_ready = sum(one.state == READY for one in found) >= ENOUGH_READY or edition not in enough and any(one.state != NOT_AVAILABLE for one in found)
        if is_ready or time.monotonic() > until:
            break
        edition.prove(least)
    for edition in found:
        if edition.ways and edition.state == NOT_AVAILABLE:
            seeds, way = max(edition.ways, key=lambda pair: pair[0])
            edition.set(UNCERTAIN, "not_checked" if seeds >= least else "few_seeds", {"mode": "file", "md5": edition.said["md5"], "id": str(way["source_id"]), "name": str(way.get("name") or "")}, way["btih"], seeds)
    return [edition.said for edition in sorted(found, key=Edition.rank)][:MOST_KEPT]


def is_at_source_z(work: Work) -> bool:
    return any(str(row.get("source_id") or "").startswith("zlib3:") or any("zlib" in str(path.get("torrent_path") or "") for path in row.get("torrent_paths") or []) for row in work.rows)


def told(work: Work, editions: list[dict], asked: Asked) -> dict[str, Any]:
    first = editions[0] if editions else {"state": UNCERTAIN, "reason": "not_checked"}
    years = sorted({year for row in work.rows if (year := year_of(row))})
    row = work.rows[0]
    return {
        "name": " ".join(filter(None, key_of({"title": work.title, "author": work.author}))), "title": work.title, "author": work.author, "year": first.get("year") or (years[-1] if years else None), "language": ",".join(sorted(work.tongues)[:3]),
        "kind": "article" if work.is_article else "book", "found_by": work.found_by, "points": round(work.points, 2), "copies": work.copies(),
        "state": first["state"], "reason": first["reason"], "at_source_z": is_at_source_z(work), "editions": editions, **({"journal": row["journal"]} if row.get("journal") else {})}


def finished(jobs: dict[Future, str], seconds: float) -> tuple[list[tuple[str, Any]], set[str]]:
    done, late = wait(jobs, timeout=max(0.0, seconds))
    silent, answers = {jobs[job] for job in late}, []
    for job in filter(done.__contains__, jobs):
        try:
            answers.append((jobs[job], job.result()))
        except Exception:
            silent.add(jobs[job])
    return answers, silent


def wide(book_search: Callable, copies: Callable[[str], list[dict]] | None, asked: Asked, least: int = READY_SEEDS) -> dict[str, Any]:
    if not _places.acquire(timeout=WAIT_SECONDS):
        raise Busy
    pool, checkers = ThreadPoolExecutor(LANES + 1, "wide"), ThreadPoolExecutor(CHECK_LANES, "wide-check")
    try:
        began = time.monotonic()
        jobs: dict[Future, str] = {}
        if copies:
            jobs[pool.submit(copies, asked.wordings[0] if asked.wordings else asked.author)] = "copies"
        for name, search in searches_for(asked, book_search):
            jobs[pool.submit(search)] = "local index"
        answers, silent = finished(jobs, SEARCH_SECONDS)
        rows = [row for _, found in answers for row in found] + [dict(row) for row in asked.more]
        works = ranked(works_of(rows), asked)
        best = works[:max(asked.limit, 20)]
        digests = {row["md5"] for work in best for row in work.rows[:40] if row.get("md5")}
        known: dict[str, list[dict]] = {}
        if digests and "native" in fed.installed():
            import native_aa

            known = native_aa.search_digests(digests)
        until = max(began + ALL_SECONDS, time.monotonic() + LEAST_CHECK_SECONDS)
        checks = {checkers.submit(editions_of, work, asked, book_search, known, until, least): number for number, work in enumerate(best)}
        wait(checks, timeout=until - time.monotonic() + LATE_SECONDS)
        editions = {number: job.result() for job, number in checks.items() if job.done() and not job.exception()}
        return {
            "works": [told(work, editions.get(number, []), asked) for number, work in enumerate(best)], "count": len(works),
            "asked": sorted(set(jobs.values())), "silent": sorted(silent), "seconds": round(time.monotonic() - began, 2)}
    finally:
        for one in (pool, checkers):
            one.shutdown(wait=False, cancel_futures=True)
        _places.release()
