import json
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path
from urllib.parse import quote, unquote


DOWN = (502, "The remote index did not answer.")
KEY = (403, "The remote index does not accept the key.")
WIDE = (400, "This search is too wide for the remote index. Add a word.")
BUSY = (429, "The remote index is busy. Try again in a minute.")
REFUSALS = {
    "unauthorized": KEY,
    "forbidden": KEY,
    "insufficient_credits": (402, "The account of the remote index has no credit."),
    "query_exposure_exhausted": WIDE,
    "runtime_deadline_exceeded": WIDE,
    "rate_limited": BUSY,
    "query_capacity_exhausted": BUSY,
    "query_preempted": BUSY,
    "priced_out": BUSY,
}
BUDGET_NANODOLLARS = 20_000_000
SAME_ANSWER_SECONDS = 86_400


class ScryError(ValueError):
    def __init__(self, code="", spent=0):
        self.code = code
        self.spent = spent
        self.status, message = REFUSALS.get(code, DOWN)
        super().__init__(message)


class NoKey(ScryError):
    def __init__(self):
        super().__init__("unauthorized")
        self.args = ("Set SCRY_API_KEY for online lookup.",)


def scry_key():
    key = os.environ.get("SCRY_API_KEY", "").strip()
    if not key and sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as settings:
                key = str(winreg.QueryValueEx(settings, "SCRY_API_KEY")[0]).strip()
        except OSError:
            pass
    path = Path.home() / ".scry-key"
    if not key and path.is_file():
        key = path.read_text().strip()
    return key


def read_answer(raw):
    if not raw.lstrip().startswith("{"):
        raw = next(
            line[5:].strip() for line in raw.splitlines() if line.startswith("data:")
        )
    result = json.loads(raw)["result"]
    text = result["content"][0]["text"]
    if result.get("isError") or text.startswith('{"error"'):
        refusal = json.JSONDecoder().raw_decode(text)[0]["error"]
        raise ScryError(refusal["code"], (refusal.get("details") or {}).get("spend_nanodollars") or 0)
    return text


def scry_sql(sql, max_seconds, **bounds):
    return ask_scry(
        "sql",
        {
            "sql": sql,
            "max_seconds": max_seconds,
            "budget_nanodollars": BUDGET_NANODOLLARS,
            "max_staleness_seconds": SAME_ANSWER_SECONDS,
            **bounds,
        },
    )


def scry_credit():
    account = ask_scry("whoami", {})
    return sum(int(value) for value in re.findall(r'"(?:scry_credit|promo_credit|paid)_balance_nanodollars":\s*(\d+)', account))


def ask_scry(tool, arguments):
    key = scry_key()
    if not key:
        raise NoKey()
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool, "arguments": arguments},
    }
    req = urllib.request.Request(
        "https://mcp.scry.io",
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": "Bearer " + key,
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        },
    )
    try:
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                return read_answer(response.read().decode())
        except urllib.error.HTTPError as refused:
            with refused:
                return read_answer(refused.read().decode())
    except ScryError:
        raise
    except (OSError, ValueError, KeyError, IndexError, TypeError, StopIteration) as exc:
        raise ScryError() from exc


FAMILIES = ("files", "journals", "metadata")
CONSIDERED = 2000
ALL_WORDS = 2


def parse_doi(value):
    value = value.strip()
    if re.match(r"^https?://(?:dx\.)?doi\.org/", value, re.IGNORECASE):
        value = unquote(value.split("/", 3)[3])
    value = re.sub(r"^doi:\s*", "", value, flags=re.IGNORECASE).lower()
    if re.fullmatch(r"10\.[0-9]{4,9}/[^\s\x00-\x1f]+", value):
        return value
    return None


def parse_isbn(value):
    value = re.sub(r"^isbn(?:-1[03])?:?\s*", "", value.strip(), flags=re.I)
    value = re.sub(r"[- ]", "", value).upper()
    if re.fullmatch(r"97[89][0-9]{10}", value):
        return value
    if not re.fullmatch(r"[0-9]{9}[0-9X]", value):
        return None
    body = "978" + value[:9]
    total = sum(int(digit) * (3 if place % 2 else 1) for place, digit in enumerate(body))
    return body + str(-total % 10)


def words_of(text):
    text = unicodedata.normalize("NFC", text).lower()
    return [word for word in re.findall(r"[^\W_]+", text)[:16] if word.isalnum()]


def spellings(word):
    plain = "".join(
        mark for mark in unicodedata.normalize("NFD", word) if unicodedata.category(mark) != "Mn"
    )
    plain = unicodedata.normalize("NFC", plain)
    forms = [form for base in (word, plain) for form in (base, base.capitalize(), base.upper())]
    return list(dict.fromkeys(re.sub("[A-Z]", lambda m: m[0].lower(), form) for form in forms))


def quoted(values):
    return "[" + ",".join(f"'{value}'" for value in values) + "]"


def within(field, word):
    return f"multiSearchAnyCaseInsensitiveUTF8({field},{quoted(spellings(word))})"


def closeness(phrase, words):
    if not words:
        return "0"
    bare_title = "trimBoth(replaceRegexpAll(lowerUTF8(title),'[^\\\\p{L}\\\\p{N}]+',' '))"
    names = "leftUTF8(author,100)"
    everywhere = " AND ".join(within(f"concat(title,' ',{names})", word) for word in words)
    named = " OR ".join(within("title", word) for word in words)
    if len(words) > 1:
        named += " OR (" + " AND ".join(within(names, word) for word in words) + ")"
    same_title = f"4*({bare_title}='{' '.join(phrase)}')+" if phrase else ""
    return f"{same_title}{ALL_WORDS}*({everywhere})+({named})"


def agreeing_first(hits):
    titles = [set(words_of(hit["title"])) for hit in hits]
    shared = Counter(word for title in titles for word in title)
    for hit, title in zip(hits, titles):
        share = sum(shared[word] for word in title) / (len(title) * len(hits)) if title else 0
        hit["closeness"] = ALL_WORDS + round(share, 1) if share >= 1 / 3 else 0
    return sorted(hits, key=lambda hit: -hit["closeness"])


def record(row, requested_doi):
    keys = (
        "title",
        "author",
        "year",
        "lang",
        "format",
        "record_id",
        "content_type",
        "family",
    )
    hit = dict(zip(keys, row))
    hit["source_id"] = "Scry"
    snapshot, has_file, has_paper_fulltext, filesize, md5, sha1, sha256, close = row[9:]
    hit.update(
        snapshot=snapshot,
        has_file=bool(has_file),
        has_paper_fulltext=bool(has_paper_fulltext),
        filesize=filesize,
        closeness=close,
    )
    for algorithm, values, length in (
        ("md5", md5, 32),
        ("sha1", sha1, 40),
        ("sha256", sha256, 64),
    ):
        candidates = sorted(
            {
                v.lower()
                for v in values
                if len(v) == length
                and re.fullmatch("[a-fA-F0-9]+", v)
                and algorithm + ":" + v.lower() != hit["record_id"].lower()
            }
        )
        if candidates:
            hit[algorithm + "_candidates"] = candidates
    rid = hit["record_id"]
    if re.fullmatch("md5:[0-9a-fA-F]{32}", rid):
        hit["md5"] = rid[4:].lower()
    dois = {value for raw in row[8] if (value := parse_doi(raw))}
    doi = requested_doi or parse_doi(rid)
    if not doi and len(dois) == 1:
        doi = next(iter(dois))
    if doi:
        hit["doi"] = doi
        hit["url"] = "https://doi.org/" + quote(doi, safe="/:;()")
    elif dois:
        hit["doi_candidates"] = sorted(dois)
    return hit


FIELDS = """title, author, year, arrayStringConcat(language_codes,',') AS languages, extension, record_id,
    content_type, family, doi, snapshot, has_file, has_paper_fulltext, filesize,
    identifiers['md5'] AS md5s, identifiers['sha1'] AS sha1s, identifiers['sha256'] AS sha256s"""


def lookup(q, title, author, limit, family="files", content_type=None, spent=None):
    if family not in FAMILIES:
        raise ValueError("Unknown Scry family")
    q = q.strip()
    doi = parse_doi(q)
    if doi and family == "files":
        family = "journals"
    conditions = [f"family='{family}'"]
    if doi:
        conditions.append(f"has(doi, unhex('{doi.encode().hex()}'))")
        q = ""
    isbn = parse_isbn(q)
    if isbn:
        conditions.append(f"has(isbn13,'{isbn}')")
        q = ""
    if q.lower().startswith("md5:"):
        q = q[4:]
    if re.fullmatch("[0-9a-fA-F]{32}", q):
        conditions.append(f"record_id='md5:{q.lower()}'")
        q = ""
    asked, tokens, short = {}, [], []
    for field, text in [("", q), ("title", title), ("author", author)]:
        asked[field] = words_of(text)
        for word in asked[field]:
            if len(word) < 2 and re.search("[\u3040-\u30ff\u3400-\u9fff]", word):
                short.append(within(field or "concat(title,' ',author)", word))
                continue
            if len(word) > 1 and re.search("[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7a3]", word):
                conditions.append(f"search_text_cjk LIKE '%{word}%'")
            elif word.isascii():
                tokens.append(word)
            else:
                conditions.append(f"hasAnyTokens(search_text_lc,{quoted(spellings(word))})")
            if field:
                conditions.append(within(field, word))
    if tokens:
        conditions.append(
            "hasAllTokens(search_text_lc,tokens('" + " ".join(tokens) + "'))"
        )
    if len(conditions) == 1:
        if short:
            raise ValueError("Use two or more characters.")
        return []
    conditions += short
    words = [word for field in asked.values() for word in field]
    if content_type:
        if not re.fullmatch("[a-z_]{1,64}", content_type):
            raise ValueError("Invalid content type")
        conditions.append(f"content_type='{content_type}'")
    sql = (
        """SELECT title, author, year, languages, extension, record_id, content_type, family, doi,
    snapshot, has_file, has_paper_fulltext, filesize, md5s, sha1s, sha256s, """
        + closeness(asked["title"] or asked[""], words)
        + """ AS closeness
    FROM (SELECT """
        + FIELDS
        + """ FROM books.catalog WHERE """
        + " AND ".join(conditions)
        + f""" LIMIT {CONSIDERED})
    ORDER BY closeness DESC, title='' ASC, lengthUTF8(title) ASC, record_id ASC LIMIT {max(1, min(int(limit), 100))}"""
    )
    try:
        result = json.loads(scry_sql(sql, max_seconds=10))
    except ScryError as refused:
        if spent is not None:
            spent.append(refused.spent)
        raise
    if spent is not None:
        spent.append(result.get("spend_nanodollars") or 0)
    if result.get("deadline_partial"):
        print("Scry timed out. Results may be incomplete.", file=sys.stderr)
    hits = [record(row, doi) for row in result["rows"]]
    return agreeing_first(hits) if isbn and not words else hits
