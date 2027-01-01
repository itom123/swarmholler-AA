import importlib
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import zip_longest

import aa_dois
from data_home import data_root

ROOT = data_root()
KNOWN_HERE = 500
COMPANION = re.compile(
    r"\b(?:solutions?|answers?|summary|workbook|instructors?|manual|guide|errata|lösungen|corrigés|solucionario)\b"
    "|решебник|习题|習題|题解|題解|答案|解答|辅导|輔導|해설|풀이|解説"
)
MAIN_TITLE = re.compile(r"[:;,.=(\[/：；，。（［【〔·]| [-–—] ")
LOCAL = {
    "native": "native_aa",
    "books": "swarmholler",
    "libgen": "libgen",
    "zlib3": "zlib3",
    "iacr": "papers",
    "arxiv": "arxiv_index",
}
DATABASES = {
    k: ROOT / (("arxiv" if k == "arxiv" else v) + ".db") for k, v in LOCAL.items()
}


def installed():
    found = []
    for key, path in DATABASES.items():
        try:
            if path.is_file() and path.stat().st_size > 0:
                found.append(key)
        except OSError:
            continue
    return found


def merge(groups):
    seen = set()
    for batch in zip_longest(*groups):
        for hit in batch:
            if not hit:
                continue
            key = hit.get("md5") or hit.get("record_id") or hit["source_id"]
            if key not in seen:
                seen.add(key)
                yield hit


def local(book_search, catalog, q="", title="", author="", offset=0, limit=40):
    def run(key):
        query = (
            book_search
            if key == "books"
            else importlib.import_module(LOCAL[key]).search
        )
        return query(
            q,
            title,
            author,
            0 if catalog == "all" else offset,
            limit + offset if catalog == "all" else limit,
        )

    if q.lower().startswith("md5:"):
        q=q[4:]
    if catalog == "all" and not (title or author):
        import scimag
        from scry_lookup import parse_doi

        if doi := parse_doi(q):
            rows = run("native") if DATABASES["native"].is_file() else []
            for r in scimag.lookup(doi):
                if any(h.get("md5") == r["md5"] for h in rows):
                    continue
                rows.append(
                    dict(
                        source_id="scimag:" + str(r["scimag_id"]),
                        doi=doi,
                        url="https://doi.org/" + doi,
                        md5=r["md5"],
                        title=doi,
                        format="pdf",
                    )
                )
            if not rows and aa_dois.contains(doi):
                rows.append(
                    dict(
                        source_id="scihub:" + doi,
                        title=doi,
                        doi=doi,
                        url="https://doi.org/" + doi,
                    )
                )
            return rows[offset : offset + limit]
    if catalog == "all":
        available = installed()
        if not available:
            raise ValueError("No catalogs installed")
        with ThreadPoolExecutor(max_workers=4) as pool:
            rows = list(merge(pool.map(run, available)))
        return rows[offset : offset + limit]
    if catalog not in installed():
        raise ValueError("Build the selected index first")
    return run(catalog)


def holds(title, book):
    return f" {book} " in f" {title} " or not book.isascii() and book in title


def companions(rows, asked=()):
    from scry_lookup import words_of

    def names(text):
        return {word for word in words_of(text) if len(word) > 2 or not word.isascii()}

    asked = " ".join(asked)
    titles = {hit["record_id"]: " ".join(words_of(hit["title"])) for hit in rows}
    named = {hit["record_id"]: " ".join(words_of(hit["author"])) + " " + titles[hit["record_id"]] for hit in rows}
    signs = {number: set(COMPANION.findall(title)) for number, title in titles.items()}
    often = Counter(sign for found in signs.values() for sign in found)
    usual = {sign for sign, times in often.items() if sign in asked or times > len(titles) / 2}
    doubtful = {number for number, found in signs.items() if found and not found & usual}
    books = {
        (" ".join(words_of(MAIN_TITLE.split(hit["title"])[0])), frozenset(names(hit["author"])))
        for hit in rows
        if hit["record_id"] not in doubtful
    }
    return {
        hit["record_id"]
        for hit in rows
        if hit["record_id"] in doubtful
        and any(
            book and holds(titles[hit["record_id"]], book) and any(holds(named[hit["record_id"]], name) for name in authors)
            for book, authors in books
        )
    }


def closest(rows, asked=()):
    from scry_lookup import ALL_WORDS, words_of

    rows = list(rows)
    beside = companions(rows, asked)

    def order(hit):
        return (
            hit["closeness"] < ALL_WORDS,
            not hit["has_file"],
            hit["record_id"] in beside,
            -hit["closeness"],
            not hit["title"],
            len(hit["title"]),
        )

    seen = set()
    for hit in sorted(rows, key=order):
        if hit["family"] == "metadata":
            card = ("".join(words_of(hit["title"])), hit["year"], "".join(sorted(words_of(hit["author"]))))
            if card in seen:
                continue
            seen.add(card)
        yield hit


def remote(q, title, author, limit, family="all", content_type=None, spent=None):
    from scry_lookup import ScryError, lookup, parse_doi, parse_isbn, words_of

    if family not in ("all", "held"):
        return lookup(q, title, author, limit, family, content_type, spent)
    families = ["journals"] if parse_doi(q) else ["files", "journals", "metadata"]
    if re.fullmatch(r"(?:md5:)?[a-f0-9]{32}", q, re.I):
        families = ["files", "journals"]
    elif parse_isbn(q):
        families = ["files", "metadata"]
    if family == "held":
        families = [name for name in families if name != "metadata"]

    def run(f):
        try:
            return lookup(q, title, author, limit, f, content_type, spent)
        except ScryError as refused:
            return refused

    with ThreadPoolExecutor(max_workers=3) as pool:
        answers = list(pool.map(run, families))
    groups = [answer for answer in answers if not isinstance(answer, ScryError)]
    if not groups:
        raise answers[0]
    return list(closest(merge(groups), words_of(f"{q} {title} {author}")))[:limit]


def with_line(book_search, line, count):
    from scry_lines import quotes

    rows, cost = quotes(line, count=count)
    enrich(rows, book_search)
    return rows, cost


def deeper(book_search, q, title, author, limit=60, count=None):
    from scry_lines import Unfit, is_sentence, quoted

    line = "" if title or author else quoted(q)
    if line:
        try:
            return with_line(book_search, line, count)
        except Unfit:
            pass

    def here():
        try:
            return local(book_search, "all", q, title, author, limit=KNOWN_HERE)
        except ValueError:
            return []

    spent = []
    with ThreadPoolExecutor(max_workers=1) as pool:
        known = pool.submit(here)
        try:
            found = remote(q, title, author, limit, "held", spent=spent)
            known = known.result()
            if not found and not known:
                cards = remote(q, title, author, limit, "metadata", spent=spent)
                if cards or title or author or not is_sentence(q):
                    return cards, sum(spent)
                try:
                    rows, cost = with_line(book_search, q, count)
                except ValueError as refused:
                    rows, cost = [], getattr(refused, "spent", 0)
                return rows, sum(spent) + cost
        except ValueError as refused:
            refused.spent = sum(spent)
            raise
    digests = {row["md5"] for row in known if row.get("md5")}
    papers = {row["doi"] for row in known if row.get("doi")}
    new = [row for row in found if (row["md5"] not in digests if row.get("md5") else row.get("doi") not in papers)]
    enrich(new, book_search)
    at_hand = [row for row in new if row.get("btih") or row.get("doi")]
    return at_hand or ([] if known else new), sum(spent)


def sources(book_search, digest, native_cache=None):
    import archive_map

    hits = []
    if DATABASES["books"].is_file() and (ROOT / "releases.db").is_file():
        hits.extend(r for r in book_search(digest, limit=-1) if r.get("btih"))
    if DATABASES["zlib3"].is_file():
        import zlib3

        hits.extend(
            r for r in zlib3.search(digest) if r.get("btih") and r.get("md5") == digest
        )
    from releases import libgen_release, native_releases

    if DATABASES["native"].is_file():
        import native_aa

        rows = (
            native_cache.get(digest, [])
            if native_cache is not None
            else native_aa.search(digest)
        )
        for row in rows:
            hits.extend(native_releases(row))
    if DATABASES["libgen"].is_file():
        import libgen

        for row in libgen.search(digest):
            mapped = libgen_release(row)
            if mapped:
                hits.append(mapped)
    for r in archive_map.lookup(digest):
        r.update(
            source_id="file:" + r["btih"] + ":" + str(r["index"]), format=r["extension"]
        )
        hits.append(r)
    viable = []
    for hit in hits:
        btih = str(hit.get("btih") or "").lower()
        if not btih:
            continue
        if archive_map.is_parked_btih(btih):
            continue
        meta = archive_map.release_meta(btih) or {}
        hit["seeders"] = int(meta.get("seeders") or hit.get("seeders") or 0)
        hit["embargo"] = bool(meta.get("embargo") or hit.get("embargo") or False)
        viable.append(hit)
    return viable


def file_size(row):
    import archive_map
    import byteoffset_index

    if digest := row.get("md5"):
        return archive_map.size(digest) or byteoffset_index.size(digest)
    copies = row.get("scimag") or []
    return copies[0].get("filesize", 0) if len(copies) == 1 else 0


def enrich(rows, book_search):
    import scimag

    candidate_cache = {}
    digests = [
        row["md5"]
        for row in rows
        if row.get("md5") and not row.get("btih")
    ]
    native_cache = None
    if digests and DATABASES["native"].is_file():
        import native_aa

        native_cache = native_aa.search_digests(set(digests))
    for row in rows:
        if row.get("doi"):
            row["aa_scihub"] = aa_dois.contains(row["doi"])
            refs = scimag.lookup(row["doi"])
            if refs:
                row["scimag"] = refs
                if len(refs) == 1:
                    row["scimag_match"] = bool(
                        row.get("md5") and row.get("md5") == refs[0]["md5"]
                    )
        if row.get("md5") and not row.get("btih"):
            digest = row["md5"]
            if digest not in candidate_cache:
                candidate_cache[digest] = sources(
                    book_search, digest, native_cache=native_cache
                )
            candidates = candidate_cache[digest]
            if candidates:
                preferred = next(
                    (c for c in candidates if c["source_id"] == row["source_id"]),
                    None,
                )
                choice = max(
                    candidates,
                    key=lambda c: (
                        int(c.get("seeders") or 0),
                        c is preferred,
                    ),
                )
                row.update(
                    name=choice["name"],
                    btih=choice["btih"],
                    download_id=choice["source_id"],
                    seeders=choice.get("seeders", 0),
                )
        elif row.get("btih"):
            import archive_map

            meta = archive_map.release_meta(row["btih"]) or {}
            row.setdefault("seeders", int(meta.get("seeders") or 0))
        if not (row.get("filesize") or row.get("filesize_reported")) and (size := file_size(row)):
            row["filesize"] = size
    return rows
