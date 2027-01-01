import json
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from itertools import combinations
from urllib.parse import quote, unquote

import scry_lookup
from scry_lookup import FIELDS, ScryError, parse_doi, record, spellings, words_of

CEILING = 6_000_000
OF_BOOKS, OF_PAPERS, OF_EDITIONS = 15_000_000, 10_000_000, 12_000_000
SECONDS = 8
MOST_LETTERS = 400_000
FOUND_AT_MOST = 30
SHOWN_AT_MOST = 24
ROOM = 420
RARE_WORDS, ALL_WORDS = 5, 6
SPARE = 1
UNKNOWN, KNOWN_WELL = 40, 3000
PHRASE_WORDS = 4
PHRASES = 12
PIECE = (5, 12)
LEAST_RUN = {False: 3, True: 5}
ENOUGH = {False: 5, True: 8}
NEAR = 8
LEAST_LINE = {False: 4, True: 6}
LONGEST_LINE = 1200
SENTENCE_UNITS = {False: 6, True: 10}
OWN_WORK = 0.9
EDITIONS = 8
FORMS = 600
PARTS_OF_EACH = 3
TYPED = frozenset(("epub", "mobi", "azw3", "fb2", "txt"))
SIGNS, SIGN = 12, 3
LIKE, SURE = 0.34, 0.6
CLEAR = 1.35
ANOTHER_VERSION = 0.8

WIDE = "\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff"
UNIT = re.compile(rf"[{WIDE}]|[^\W_{WIDE}]+")
RUN = re.compile(rf"[^\W\d_{WIDE}]+(?: [^\W\d_{WIDE}]+)*")
WIDE_RUN = re.compile(rf"[{WIDE}]+")
BROKEN = re.compile(r"(?<=[^\W\d_])[-\u00ad\u2010]\s*\n\s*(?=[^\W\d_])")
SENTENCE = re.compile(r"[^.!?。！？;；\n]+(?:[.!?。！？;；]+[”’»」』\")]*|\n|$)")
FULL_STOP = re.compile(r"(?<=[.!?])\s+")
SUBTITLE = re.compile(r"\s*[:：(（\[【;；=/|]\s*|\s+[-–—]\s+")
QUOTED = re.compile(r"[\"“”„«»「『‘']+([^\"“”„«»「」『』]+)[\"“”„«»」』’']+")
FILE_NAME = re.compile(r"\.(?:pdf|epub|txt|djvu|mobi|azw3?)$", re.I)
COMMON = frozenset(
    """about above after again against almost alone along already also although always among another anyone anything around away back became because become
    been before began behind being below best better between both bring brought came cannot certain come could course done down during each either else enough
    even ever every everyone everything fact felt find first found four from full gave give given goes going gone good great half hand hands have having head
    help here herself high himself however itself just keep kept kind knew know known large last later least leave left less life light like line little live
    long look looked made make many matter mean means might mind more most much must myself name near need never next night nothing often once only open order
    other others ought ours over part people perhaps person place point possible present question quite rather real really reason right round said same seem
    seemed seems seen sense several shall should show side since small some someone something sometimes soon state still story such sure take taken tell than
    that their them themselves then there therefore these they thing things think this those though thought three through thus time times today together told
    took toward towards true turn turned under understand until upon used using very want water ways well went were what whatever when where whether which while
    white whole whom whose will wish with within without woman women word words work world would year years young your yourself""".split()
)


class Unfit(ValueError):
    pass


def low(text):
    return re.sub("[A-Z]", lambda letter: letter[0].lower(), text)


def tidy(text):
    return " ".join(BROKEN.sub("", unicodedata.normalize("NFC", text)).split())


def units(text):
    return [(unicodedata.normalize("NFKC", found[0]).casefold(), *found.span()) for found in UNIT.finditer(text)]


def is_wide(text):
    wide = sum(len(run) for run in WIDE_RUN.findall(text))
    return wide * 2 > sum(mark.isalnum() for mark in text)


def literal(text):
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def listed(values):
    return "[" + ",".join(literal(value) for value in values) + "]"


class Line:
    def __init__(self, text, count=None):
        self.text = tidy(text)
        self.wide = self.is_rare = is_wide(self.text)
        self.units = [unit for unit, _, _ in units(self.text)]
        if len(self.units) < LEAST_LINE[self.wide] or len(self.text) > LONGEST_LINE:
            raise Unfit("Select a whole line.")
        self.words = [] if self.wide else self._rare(count)
        self.phrases = self._pieces() if self.wide else self._phrases()
        if not self.phrases or not self.wide and (len(self.words) < 3 or low(self.words[0]) in COMMON):
            raise Unfit("Select a longer line.")

    def _rare(self, count):
        def seen(word):
            return max(count(word.casefold()) if count else 0, UNKNOWN)

        def words_in(sentence):
            words = {low(word): word for run in RUN.findall(sentence) for word in run.split() if len(word) > 3}
            rare = sorted((word for word in words if word.casefold() not in COMMON), key=lambda word: (seen(word), -len(word), word))[:RARE_WORDS]
            usual = sorted(words.keys() - set(rare), key=lambda word: (-len(word), word))
            kept = rare if len(rare) > 3 else (rare + usual)[:ALL_WORDS]
            return [words[word] for word in kept], sum(1 / seen(word) for word in rare[:4]), len(rare) > 1 and seen(rare[1]) < KNOWN_WELL

        words, _, self.is_rare = max((words_in(sentence) for sentence in FULL_STOP.split(self.text)), key=lambda found: found[1])
        return words

    def _phrases(self):
        found = []
        for run in RUN.findall(low(self.text)):
            words = run.split()
            size = min(PHRASE_WORDS, len(words))
            found += [" ".join(words[at : at + size]) for at in range(len(words) - size + 1)]
        found = [phrase for phrase in dict.fromkeys(found) if " " in phrase and len(phrase) > 9]
        words = {low(word) for word in self.words}
        rare = [phrase for phrase in found if words & set(phrase.split())]
        return (rare + [phrase for phrase in found if phrase not in rare])[:PHRASES]

    def _pieces(self):
        least, most = PIECE
        runs = sorted((run for run in WIDE_RUN.findall(self.text) if len(run) >= least), key=len, reverse=True)
        return [run[:most] for run in runs[:2]]

    def sought(self, of_books, spare=0):
        if self.wide:
            field = "lower(ifNull(text,''))" if of_books else "lower(text)"
            return "(" + " OR ".join(f"{field} LIKE {literal('%' + piece + '%')}" for piece in self.phrases) + ")"
        if of_books:
            some = combinations(map(low, self.words), len(self.words) - spare)
            return "(" + " OR ".join(f"hasAllTokens(lower(text),{listed(words)})" for words in some) + ")"
        return f"hasAllTokens(text,{listed(self.words)})"

    def proof(self, text):
        text = BROKEN.sub("", text)
        found = units(text)
        blocks = [
            block
            for block in SequenceMatcher(None, self.units, [unit for unit, _, _ in found], autojunk=False).get_matching_blocks()
            if block.size >= min(LEAST_RUN[self.wide], len(self.units))
        ]
        if not blocks:
            return None
        most = max(range(len(blocks)), key=lambda at: blocks[at].size)
        if blocks[most].size < min(ENOUGH[self.wide], len(self.units)):
            return None
        first = last = most
        while first and blocks[first].b - blocks[first - 1].b - blocks[first - 1].size <= NEAR:
            first -= 1
        while last + 1 < len(blocks) and blocks[last + 1].b - blocks[last].b - blocks[last].size <= NEAR:
            last += 1
        kept = blocks[first : last + 1]
        start, end = found[kept[0].b][1], found[kept[-1].b + kept[-1].size - 1][2]
        before, after = text[:start], text[end:]
        return {
            "before": " ".join(before.split(" ", 1)[-1].split()) + (" " if before[-1:].isspace() else ""),
            "hit": " ".join(text[start:end].split()),
            "after": (" " if after[:1].isspace() else "") + " ".join(after.rsplit(" ", 1)[0].split()),
            "share": round(sum(block.size for block in kept) / len(self.units), 2),
        }


class Purse:
    def __init__(self):
        self.spent = 0

    def ask(self, sql, ceiling=CEILING):
        try:
            answer = json.loads(scry_lookup.scry_sql(sql, SECONDS, budget_nanodollars=ceiling, max_chars=MOST_LETTERS))
        except ScryError as refused:
            self.spent += refused.spent
            raise
        self.spent += answer.get("spend_nanodollars") or 0
        return answer["rows"]


def at_once(*jobs):
    def run(job):
        try:
            return job()
        except ScryError as refused:
            return refused

    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        answers = list(pool.map(run, jobs))
    if all(isinstance(answer, ScryError) for answer in answers):
        raise answers[0]
    return [[] if isinstance(answer, ScryError) else answer for answer in answers]


def main_title(title):
    parts = [part for part in SUBTITLE.split(title) if words_of(part)]
    return " ".join(words_of(parts[0])) if parts else ""


def names(author):
    found = set()
    for word in words_of(author):
        if WIDE_RUN.fullmatch(word):
            found |= {word[at : at + 2] for at in range(len(word) - 1)}
        elif len(word) > 2:
            found.add("".join(mark for mark in unicodedata.normalize("NFD", word) if not unicodedata.combining(mark)))
    return found


def is_own(row, title, author, share):
    shares_name = bool(names(row["author"]) & names(author))
    own, other = main_title(title), main_title(row["title"])
    if own and own == other:
        return shares_name or not names(row["author"]) or not names(author)
    return shares_name and (share >= OWN_WORK or bool(own) and own in " ".join(words_of(row["title"])))


def is_title(title):
    return bool(re.search(r"[^\W\d_]{2}", title)) and not FILE_NAME.search(title.strip())


def passages(line, of_books, spare=0):
    at = f"multiSearchFirstPositionUTF8(replaceAll(lower(text),'\\n',' '),{listed(line.phrases)})"
    kept = "book_id, title, author, lang" if of_books else "paper_key, '', '', ''"
    relation = "books.passages" if of_books else "academic.papers"
    return (
        f"SELECT {kept}, {at} AS at, substringUTF8(text, greatest(1, toInt64(at) - {ROOM}), {2 * ROOM + len(line.text)}) AS around "
        f"FROM {relation} WHERE {line.sought(of_books, spare)} AND at > 0 LIMIT {FOUND_AT_MOST}"
    )


def proven(line, rows, title, author):
    for number, name, writer, language, _, around in rows:
        proof = line.proof(around)
        if proof:
            row = {"number": number, "title": tidy(name), "author": tidy(writer), "lang": language, "line": proof}
            if not is_own(row, title, author, proof["share"]):
                yield row


def in_catalog(purse, numbers):
    if not numbers:
        return {}
    rows = purse.ask(f"SELECT {FIELDS}, 0 FROM books.catalog WHERE record_id IN ({','.join(literal('md5:' + number) for number in numbers)}) LIMIT {2 * len(numbers)}")
    found = {}
    for row in rows:
        hit = record(row, None)
        known = found.get(hit.get("md5"))
        if hit.get("md5") and (known is None or hit["has_file"] > known["has_file"]):
            found[hit["md5"]] = hit
    return found


def books_with(purse, line, title, author, spare=0):
    works = {}
    for row in proven(line, purse.ask(passages(line, True, spare), OF_BOOKS), title, author):
        if is_title(row["title"]):
            works.setdefault(main_title(row["title"]), {}).setdefault(row["number"], row)
    ranked = sorted(works.values(), key=lambda copies: (-max(copy["line"]["share"] > 0.5 for copy in copies.values()), -len(copies)))[:SHOWN_AT_MOST]
    cards = in_catalog(purse, [number for copies in ranked for number in list(copies)[:4]])
    found = []
    for copies in ranked:
        number = max(copies, key=lambda one: (one in cards, cards.get(one, {}).get("format") in ("epub", "pdf"), copies[one]["line"]["share"]))
        copy = copies[number]
        card = cards.get(number, {"source_id": "Scry", "family": "files", "content_type": "book", "year": 0})
        found.append({**card, **{key: copy[key] for key in ("title", "lang", "line")}, "author": copy["author"] or card.get("author", ""), "copies": len(copies)})
    return found


def papers_with(purse, line, title, author):
    if not line.is_rare:
        return []
    found = {row["number"]: row["line"] for row in proven(line, purse.ask(passages(line, False), OF_PAPERS), title, author)}
    if not found:
        return []
    cards = purse.ask(
        "SELECT paper_key, doi, title, arrayStringConcat(arraySlice(authors,1,6),'; '), published_year, venue, cited_by_count "
        f"FROM academic.catalog WHERE paper_key IN ({','.join(literal(key) for key in found)}) LIMIT {2 * len(found)}"
    )
    papers, known = [], set()
    for key, doi, name, writers, year, venue, cited in sorted(cards, key=lambda card: -(card[6] or 0)):
        card = {"title": tidy(name), "author": tidy(writers or "")}
        seen = (main_title(name), year)
        if not is_title(name) or seen in known or is_own(card, title, author, found[key]["share"]):
            continue
        known.add(seen)
        doi = parse_doi(doi or unquote(key))
        papers.append(
            {
                **card, "year": year, "journal": tidy(venue or ""), "line": found[key], "cited": cited or 0, "source_id": "Scry", "family": "journals",
                "content_type": "journal_article", "format": "pdf", **({"doi": doi, "record_id": "doi:" + doi, "url": "https://doi.org/" + quote(doi, safe="/:;()")} if doi else {}),
            }
        )
    return papers[:SHOWN_AT_MOST]


def is_sentence(text):
    return len(units(text)) >= SENTENCE_UNITS[is_wide(text)]


def quoted(text):
    found = QUOTED.fullmatch(text.strip())
    return found[1].strip() if found else ""


def quotes(text, title="", author="", count=None, has_papers=True):
    line, purse = Line(text, count), Purse()
    try:
        books, papers = at_once(lambda: books_with(purse, line, title, author), lambda: papers_with(purse, line, title, author) if has_papers else [])
        if not books and not papers and len(line.words) >= RARE_WORDS:
            books = books_with(purse, line, title, author, SPARE)
    except ScryError as refused:
        refused.spent = purse.spent
        raise
    known = {main_title(book["title"]) for book in books}
    return books + [paper for paper in papers if main_title(paper["title"]) not in known], purse.spent


def grams(found):
    words = [unit for unit in found if len(unit) > 3 or WIDE_RUN.fullmatch(unit)]
    if sum(bool(WIDE_RUN.fullmatch(unit)) for unit in found) * 2 > len(found):
        return set(words) | set(zip(words, words[1:]))
    return {word[:5] for word in words}


def likeness(one, other):
    return 2 * len(one & other) / (len(one) + len(other)) if one and other else 0


def closest_part(said, text):
    wanted = [unit for unit, _, _ in units(said)]
    goal, parts = grams(wanted), [found.span() for found in SENTENCE.finditer(text) if UNIT.search(found[0])]
    sized = [[unit for unit, _, _ in units(text[start:end])] for start, end in parts]
    best = (0, 0, 0)
    for first in range(len(parts)):
        here = []
        for last in range(first, len(parts)):
            here += sized[last]
            if len(here) > max(1.9 * len(wanted), 12):
                break
            best = max(best, (likeness(goal, grams(here)), -first, -last))
    if not best[0]:
        return None
    first, last = -best[1], -best[2]
    start, end = parts[first][0], parts[last][1]
    return {"like": best[0], "before": text[:start][-ROOM:], "hit": text[start:end].strip(), "after": text[end:][:ROOM]}


def title_test(title):
    words = words_of(title)
    wide = [word for word in words if WIDE_RUN.search(word)]
    tests = [f"search_text_cjk LIKE {literal('%' + word + '%')}" for word in wide if len(word) > 1]
    plain = [word for word in words if word.isascii()]
    if plain:
        tests.append(f"hasAllTokens(search_text_lc,tokens({literal(' '.join(plain))}))")
    tests += [f"hasAnyTokens(search_text_lc,{listed(spellings(word))})" for word in words if word not in wide and word not in plain]
    return "(" + " AND ".join(tests) + ")" if tests else ""


def author_test(authors):
    forms = []
    for author in authors:
        words = [word for word in words_of(author) if len(word) > 1]
        if words:
            forms += spellings(words[-1])
            forms += [words[-1][:2]] if WIDE_RUN.fullmatch(words[-1]) and len(words[-1]) > 2 else []
    return f"multiSearchAnyCaseInsensitiveUTF8(author,{listed(list(dict.fromkeys(forms)))})" if forms else ""


def chosen(cards, titles):
    exact = {" ".join(words_of(title)) for title in titles}
    ranked = sorted(cards, key=lambda card: (main_title(card["title"]) not in exact, card["format"] not in TYPED, len(card["title"]), -(card["year"] or 0)))
    kept, seen = [], set()
    for card in ranked:
        sign = (main_title(card["title"]), card["year"])
        if sign not in seen:
            seen.add(sign)
            kept.append(card)
    return kept[:EDITIONS]


def signs_of(said, count):
    if is_wide(said):
        signs = list(dict.fromkeys(run[at : at + SIGN] for run in WIDE_RUN.findall(said) for at in range(len(run) - SIGN + 1)))
        spread = list(dict.fromkeys(signs[int(at * max(1, len(signs) / SIGNS))] for at in range(min(SIGNS, len(signs)))))
        return signs, spread and "(" + " OR ".join(f"lower(ifNull(text,'')) LIKE {literal('%' + sign + '%')}" for sign in spread) + ")"
    words = sorted({low(word) for word in re.findall(r"[^\W\d_]{4,}", said)}, key=lambda word: (count(word.casefold()) if count else 0, -len(word), word))
    forms = [form for word in words[:RARE_WORDS] for form in ([word] if word.isascii() else spellings(word))]
    return [word[:6] for word in words], forms and f"hasAnyTokens(lower(text),{listed(forms)})"


def edition(purse, wanted, count):
    titles = [title for title in wanted["titles"] if title_test(title)][:3]
    writer, (signs, part) = author_test(wanted["authors"]), signs_of(wanted["said"], count)
    if not titles or not writer or not part:
        return []
    rows = purse.ask(
        f"SELECT {FIELDS}, 0 FROM books.catalog WHERE family='files' AND startsWith(record_id,'md5:') AND ({' OR '.join(title_test(title) for title in titles)}) AND {writer} LIMIT 200"
    )
    hits = [record(row, None) for row in rows]
    cards = {card["md5"]: card for card in chosen([hit for hit in hits if hit.get("md5")], titles)}
    if not cards:
        return []
    found = {}
    nearest = purse.ask(
        f"SELECT book_id, text, arrayCount(sign -> position(lower(text), sign) > 0, {listed(signs)}) AS shared FROM books.passages "
        f"WHERE book_id IN ({','.join(map(literal, cards))}) AND {part} ORDER BY shared DESC LIMIT {PARTS_OF_EACH} BY book_id LIMIT {PARTS_OF_EACH * EDITIONS}",
        OF_EDITIONS,
    )
    for number, text, _ in nearest:
        closest = closest_part(wanted["said"], text)
        if closest:
            found.setdefault(number, []).append(closest)
    return [{**cards[number], "line": line} for number, parts in found.items() if (line := clear_best(parts))]


def counted(purse, titles, authors, forms):
    titles, writer = [title for title in titles if title_test(title)][:3], author_test(authors)
    if not titles or not writer or not forms:
        return []
    rows = purse.ask(
        f"SELECT {FIELDS}, 0 FROM books.catalog WHERE family='files' AND startsWith(record_id,'md5:') AND ({' OR '.join(title_test(title) for title in titles)}) AND {writer} LIMIT 200"
    )
    cards = {card["md5"]: card for card in chosen([hit for hit in (record(row, None) for row in rows) if hit.get("md5")], titles)}
    if not cards:
        return []
    counts = purse.ask(
        f"SELECT book_id, count(), [{','.join(f'countIf(position(text,{literal(form)})>0)' for form in forms)}] FROM books.passages "
        f"WHERE book_id IN ({','.join(map(literal, cards))}) GROUP BY book_id LIMIT {EDITIONS}",
        OF_EDITIONS,
    )
    return [{**cards[number], "parts": parts, "counts": found} for number, parts, found in counts if number in cards]


def precedent(titles, authors, forms):
    purse = Purse()
    try:
        return counted(purse, titles, authors, forms), purse.spent
    except ScryError as refused:
        refused.spent = purse.spent
        raise


def wanted_precedent(said):
    def texts(name, count, most):
        values = said.get(name)
        found = [" ".join(value.split()) for value in values if isinstance(value, str)] if isinstance(values, list) else []
        return list(dict.fromkeys(value for value in found if 0 < len(value) <= most))[:count]

    wanted = texts("titles", 4, 200), texts("authors", 4, 120), texts("forms", FORMS, 60)
    return wanted if all(wanted) else None


def clear_best(parts):
    best, *others = sorted(parts, key=lambda part: -part["like"])
    other = next((part["like"] for part in others if part["hit"] != best["hit"]), 0)
    if best["like"] < LIKE or best["like"] < min(SURE, CLEAR * other):
        return None
    return {**{key: " ".join(best[key].split()) for key in ("before", "hit", "after")}, "share": round(best["like"], 2)}


def wanted_editions(said):
    def text(value, most):
        return " ".join(value.split())[:most] if isinstance(value, str) else ""

    def texts(values, most):
        return [kept for value in values[:4] if (kept := text(value, most))] if isinstance(values, list) else []

    found = []
    for one in said[:3] if isinstance(said, list) else []:
        if isinstance(one, dict):
            wanted = {"language": text(one.get("language"), 12), "titles": texts(one.get("titles"), 200), "authors": texts(one.get("authors"), 120), "said": text(one.get("said"), LONGEST_LINE)}
            if all(wanted.values()):
                found.append(wanted)
    return found


def editions(wanted, count=None):
    purse = Purse()
    try:
        answers = at_once(*(lambda one=one: edition(purse, one, count) for one in wanted))
    except ScryError as refused:
        refused.spent = purse.spent
        raise
    found = []
    for one, rows in zip(wanted, answers):
        kept = []
        for row in sorted(rows, key=lambda row: -row["line"]["share"]):
            own = grams([unit for unit, _, _ in units(row["line"]["hit"])])
            if all(likeness(own, grams([unit for unit, _, _ in units(other["line"]["hit"])])) < ANOTHER_VERSION for other in kept):
                kept.append({**row, "language": one["language"]})
        found += kept[:2]
    return found, purse.spent
