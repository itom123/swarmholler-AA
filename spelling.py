""""Did you mean …?" for local catalogue searches.

The usual search-engine recipe (Lucene/Solr spellcheck, SymSpell), built from the library's own
index so every suggestion is a word the catalogues actually contain:

1. Dictionary. `build()` reads each catalogue's FTS5 vocabulary (`fts5vocab`, title and author
   columns) and keeps alphabetic terms with their document frequency in `suggest.db`.
2. Candidates. Symmetric-delete lookup (SymSpell, 7-character prefix, one delete on each side)
   finds dictionary terms near each typed word; candidates are ranked by Damerau-Levenshtein
   distance, then frequency. A candidate must be clearly more common than the typed word.
3. Collation. Combinations of candidates are tried in order and checked against the real index:
   a suggestion is offered only when the corrected search finds results, and clearly more of them
   than the search as typed. So "Jan Auste" -> "Jane Austen", while "Paul Auster" stays alone.

Nothing leaves the machine; no model is involved.

Prior art checked on GitHub (22 Dec 2026): the candidate step is the SymSpell symmetric-delete
algorithm (wolfgarbe/SymSpell, MIT, 3.5k stars), implemented here over SQLite instead of memory
because the catalogue vocabulary has ~2.1 million terms (symspellpy would need several GB of RAM
in the service). Dictionary spellcheckers (pyspellchecker, Hunspell, LanguageTool) and trained
models (JamSpell, NeuSpell) do not know catalogue names and titles, so they are not used.
"""
from __future__ import annotations

import math
import os
import re
import sqlite3
import threading
import time
import unicodedata
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SUGGEST_DB = Path(os.environ.get("SWARMHOLLER_SUGGEST_DB", str(ROOT / "suggest.db")))
PREFIX = 7            # SymSpell prefix length
MIN_DOC = 2           # a term must appear in at least this many records of one catalogue
MIN_LEN, MAX_LEN = 3, 24
HIT_CAP = 10000       # hit counting stops here (high enough to compare popular names)
SUGGESTABLE = 5       # a word must occur at least this often to be offered as a correction
VALID_PENALTY = math.log(5)   # replacing a real word must buy at least 5x the results
ASSOCIATION = 10             # a real-word swap with nothing misspelled must fit the rest of the search
                              # this many times better (results per occurrence of the word)
STOPWORDS = {"the", "and", "for", "with", "from", "into", "that", "this", "les", "des", "der", "die", "das", "und", "von", "del", "los", "las", "une"}
_TOKEN = re.compile(r"[^\W_]+\*?")
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")


def normalize(word: str) -> str:
    """Match the catalogues' tokenizer (unicode61, remove_diacritics 2): fold case and accents."""
    decomposed = unicodedata.normalize("NFKD", word.casefold())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _deletes(word: str) -> set[str]:
    stem = word[:PREFIX]
    out = {stem}
    for i in range(len(stem)):
        out.add(stem[:i] + stem[i + 1:])
    return out


def distance(a: str, b: str, limit: int = 2) -> int:
    """Damerau-Levenshtein (optimal string alignment), returning limit+1 once it is exceeded."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2: list[int] | None = None
    prev = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        best = cur[0]
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if prev2 is not None and i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
            best = min(best, cur[j])
        if best > limit:
            return limit + 1
        prev2, prev = prev, cur
    return prev[len(b)] if prev[len(b)] <= limit else limit + 1


# --------------------------------------------------------------------------------------- build

def _fts_table(conn: sqlite3.Connection) -> str | None:
    row = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND sql LIKE '%fts5(%' ORDER BY name LIMIT 1").fetchone()
    return row[0] if row else None


def build(out: Path = SUGGEST_DB, log=print) -> dict:
    """Read every installed catalogue's vocabulary and write a fresh suggest.db (atomic replace)."""
    import federation

    started = time.monotonic()
    freq: dict[str, int] = {}
    for key, path in federation.DATABASES.items():
        if not path.is_file() or path.stat().st_size == 0:
            continue
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        try:
            table = _fts_table(conn)
            if not table:
                continue
            conn.execute(f"CREATE VIRTUAL TABLE temp.v USING fts5vocab(main, '{table}', 'row')")
            seen = 0
            for term, doc in conn.execute("SELECT term, doc FROM temp.v WHERE doc >= ?", (MIN_DOC,)):
                if MIN_LEN <= len(term) <= MAX_LEN and term.isalpha() and not _CJK.search(term):
                    freq[term] = freq.get(term, 0) + doc
                    seen += 1
            log(f"{key}: {seen} terms ({time.monotonic() - started:.0f}s)")
        finally:
            conn.close()
    tmp = out.with_suffix(".db.building")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    try:
        db.executescript(
            "PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;"
            "CREATE TABLE terms(term TEXT PRIMARY KEY, freq INTEGER NOT NULL) WITHOUT ROWID;"
            "CREATE TABLE deletes(del TEXT NOT NULL, term TEXT NOT NULL);"
            "CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT) WITHOUT ROWID;"
        )
        db.executemany("INSERT INTO terms VALUES(?,?)", freq.items())
        def rows():
            # Only words that can be offered get delete keys; rarer ones stay for frequency lookups.
            for term, f in freq.items():
                if f >= SUGGESTABLE:
                    for d in _deletes(term):
                        yield d, term
        db.executemany("INSERT INTO deletes VALUES(?,?)", rows())
        db.execute("CREATE INDEX deletes_del ON deletes(del)")
        db.execute("INSERT INTO meta VALUES('built_at', ?), ('terms', ?)", (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), str(len(freq))))
        db.commit()
    finally:
        db.close()
    try:
        os.replace(tmp, out)
        target = out
    except PermissionError:
        # Windows: the running service has suggest.db open. Park the new dictionary next to it; the
        # service swaps it in when it next opens the dictionary (after a restart).
        target = out.with_name(out.stem + ".next.db")
        os.replace(tmp, target)
        log(f"{out.name} is in use; saved {target.name}. Restart the service to switch to it.")
    stats = {"terms": len(freq), "seconds": round(time.monotonic() - started, 1), "bytes": target.stat().st_size}
    log(f"suggest.db: {stats}")
    return stats


# ------------------------------------------------------------------------------------- suggest

_local = threading.local()


def _dictionary() -> sqlite3.Connection | None:
    conn = getattr(_local, "conn", None)
    if conn is None:
        waiting = SUGGEST_DB.with_name(SUGGEST_DB.stem + ".next.db")
        if waiting.is_file():
            try:
                os.replace(waiting, SUGGEST_DB)  # a rebuild made while the old file was open
            except OSError:
                pass
        if not SUGGEST_DB.is_file():
            return None
        conn = sqlite3.connect(f"file:{SUGGEST_DB.as_posix()}?mode=ro", uri=True, check_same_thread=False)
        _local.conn = conn
    return conn


def _frequency(conn, word: str) -> int:
    row = conn.execute("SELECT freq FROM terms WHERE term=?", (word,)).fetchone()
    return int(row[0]) if row else 0


TYPO_RATIO = 20  # a neighbour this many times more common marks the typed word as a likely typo


def typo_cost(word: str, term: str) -> float:
    """Damerau-Levenshtein distance weighted the way people mistype (a standard spellchecker
    refinement): a missed or extra doubled letter is cheapest ("poter" -> "potter"), a dropped or
    extra last letter is cheap ("jan" -> "jane", "auste" -> "austen"), and a wrong first letter is
    expensive, because people rarely get the first letter wrong ("jan" -> "van")."""
    d = distance(word, term, 2)
    if d != 1:
        return float(d)
    if abs(len(word) - len(term)) == 1:
        longer, shorter = (term, word) if len(term) > len(word) else (word, term)
        for i in range(1, len(longer)):
            if longer[i] == longer[i - 1] and longer[:i] + longer[i + 1:] == shorter:
                return 0.5
        if longer[:-1] == shorter:
            return 0.75
        if longer[1:] == shorter:
            return 1.5
    elif len(word) == len(term) and word[0] != term[0] and word[1:] == term[1:]:
        return 1.5
    return 1.0


def _plural_pair(a: str, b: str) -> bool:
    """"marks"/"mark", "boxes"/"box": the same word in another number, never a misspelling."""
    short, long_ = sorted((a, b), key=len)
    return long_ in (short + "s", short + "es")


def candidates(word: str, limit: int = 5) -> list[tuple[str, float, int, bool]]:
    """Dictionary terms near `word`: [(term, cost, freq, is_fix)].

    Catalogue records contain typos too, so "known" is relative (Norvig, SymSpell): a neighbour at
    least TYPO_RATIO times more common marks the typed word as a likely typo (`is_fix`). Neighbours
    that are merely at least as common are plausible swaps ("jan" -> "jane"), distance 1 only; whether
    a swap is worth offering is decided later against real result counts.
    """
    conn = _dictionary()
    if conn is None:
        return []
    own = _frequency(conn, word)
    max_d = 1 if len(word) <= 4 else 2
    keys = sorted(_deletes(word))
    marks = ",".join("?" * len(keys))
    rows = conn.execute(
        f"SELECT t.term, t.freq FROM (SELECT DISTINCT term FROM deletes WHERE del IN ({marks})) d "
        f"JOIN terms t ON t.term = d.term ORDER BY t.freq DESC LIMIT 400",
        keys,
    ).fetchall()
    fix_floor = max(SUGGESTABLE, own * TYPO_RATIO)
    # A swap may be somewhat less common than the typed word ("jan" is commoner than "jane" in
    # catalogues: a name and a month); the collation step decides with real result counts.
    swap_floor = max(SUGGESTABLE, own // 20)
    found = []
    for term, f in rows:
        if term == word or f < swap_floor or _plural_pair(word, term):
            continue
        is_fix = f >= fix_floor
        cost = typo_cost(word, term)
        # Swaps: one edit; two edits only towards a more common word of 5+ letters ("christy" -> "christie").
        swap_limit = 2 if (f >= own and len(word) >= 5) else 1
        if cost <= (max_d if is_fix else swap_limit):
            found.append((term, cost, int(f), is_fix))
    found.sort(key=lambda c: (not c[3], c[1], -c[2]))
    return found[:limit + 3]  # fixes first; a few extra slots so plausible swaps are not cut off


def _own_frequency(word: str) -> int:
    conn = _dictionary()
    return _frequency(conn, word) if conn else 0


def _cased(template: str, word: str) -> str:
    if template.isupper() and len(template) > 1:
        return word.upper()
    if template[:1].isupper():
        return word[:1].upper() + word[1:]
    return word


def _alternatives(text: str):
    """Per token: the typed token plus correction candidates; None when nothing is correctable."""
    tokens = _TOKEN.findall(text or "")[:8]
    options = []
    any_candidate = False
    for token in tokens:
        bare = token.rstrip("*")
        norm = normalize(bare)
        keep = [(token, 0, _own_frequency(normalize(token.rstrip("*"))), False)]
        acronym = bare.isupper() and len(bare) <= 6  # "FDE", "NASA": leave as typed
        if not token.endswith("*") and not acronym and norm not in STOPWORDS and len(norm) >= MIN_LEN and norm.isalpha() and not _CJK.search(norm):
            for term, cost, f, is_fix in candidates(norm):
                keep.append((_cased(bare, term), cost, f, not is_fix))
                any_candidate = True
        options.append(keep)
    return tokens, options, any_candidate


def suggest(q: str, title: str, author: str, count_hits) -> dict | None:
    """Return {"q","title","author","text",...} for a clearly better search, or None.

    `count_hits(q, title, author, cap)` counts matching records in the catalogue being searched.
    Collation in two stages, each checked against real result counts:
    1. fix likely typos (the best fix-only combination);
    2. on top of that, try swapping one real word at a time ("Jan" -> "Jane"); keep a swap only
       when it multiplies the results (VALID_PENALTY), at most two swaps.
    A search that already finds a fair number of records and has no likely typo is left alone.
    """
    fields = {"q": q or "", "title": title or "", "author": author or ""}
    slots, tokens = [], {}
    for name, text in fields.items():
        toks, options, _ = _alternatives(text)
        tokens[name] = toks
        slots.extend((name, i, opts) for i, opts in enumerate(options))
    if not any(len(opts) > 1 for _, _, opts in slots):
        return None

    def render(choice):
        out = {name: list(toks) for name, toks in tokens.items()}
        for (name, i, opts), k in zip(slots, choice):
            out[name][i] = opts[k][0]
        return {name: " ".join(words) for name, words in out.items()}

    cache: dict[tuple, int] = {}

    def hits(choice) -> int:
        key = tuple(choice)
        if key not in cache:
            r = render(choice)
            cache[key] = count_hits(r["q"], r["title"], r["author"], HIT_CAP)
        return cache[key]

    def score(choice, penalty=VALID_PENALTY) -> float:
        cost = sum(slots[n][2][k][1] for n, k in enumerate(choice))
        swaps = sum(1 for n, k in enumerate(choice) if k and slots[n][2][k][3])
        return math.log1p(hits(choice)) - 0.3 * cost - swaps * penalty

    base = (0,) * len(slots)
    original = hits(base)
    current, current_score = base, math.log1p(original)

    # Stage 1: likely typos only.
    fix_options = [[k for k, o in enumerate(opts) if k == 0 or not o[3]] for _, _, opts in slots]
    fix_combos = []
    for choice in product(*fix_options):
        if any(choice):
            cost = sum(slots[n][2][k][1] for n, k in enumerate(choice))
            weight = sum(math.log1p(slots[n][2][k][2]) for n, k in enumerate(choice) if k)
            fix_combos.append((cost, -weight, choice))
    fix_combos.sort()
    for _cost, _weight, choice in fix_combos[:8]:
        if hits(choice) > 0 and score(choice) > current_score:
            current, current_score = choice, score(choice)
            if hits(choice) >= HIT_CAP:
                break

    # Stage 2: real-word swaps on top.
    if current != base or original <= 5:
        # After a typo fix, or for a search that finds almost nothing: a swap must multiply the
        # results (VALID_PENALTY), at most two swaps.
        for _round in range(2):
            best_trial = None
            for n, (_name, _i, opts) in enumerate(slots):
                if current[n]:
                    continue
                for k in [k for k, opt in enumerate(opts) if k and opt[3]][:8]:
                    trial = current[:n] + (k,) + current[n + 1:]
                    if hits(trial) > 0 and score(trial) > (best_trial[1] if best_trial else current_score):
                        best_trial = (trial, score(trial))
            if best_trial is None:
                break
            current, current_score = best_trial
    else:
        # Nothing misspelled, yet a real word may be the wrong one ("virginia wolf"). Judge it by
        # association, as phrase suggesters do: results per occurrence of the word. The swap must fit
        # the rest of the search ASSOCIATION times better and must not find far fewer records.
        content = [n for n, (_name, _i, opts) in enumerate(slots) if len(normalize(opts[0][0].rstrip("*"))) >= 4]
        if 2 <= len(slots) <= 4 and original < 5000:
            best = None
            for n in content:
                opts = slots[n][2]
                own = max(1, opts[0][2])
                swaps = [k for k, opt in enumerate(opts) if k and opt[3] and len(opt[0]) >= 4]
                for k in swaps[:4]:
                    trial = current[:n] + (k,) + current[n + 1:]
                    found = hits(trial)
                    if found < max(20, original / 2):
                        continue
                    ratio = (found / max(1, opts[k][2])) / ((original + 1) / own)
                    if ratio >= ASSOCIATION and (best is None or ratio > best[1]):
                        best = (trial, ratio)
            if best:
                current = best[0]
                current_score = math.inf  # accepted on association, not on the count rule below

    if current == base:
        return None
    found = hits(current)
    if original and current_score != math.inf and (found < max(3 * original, original + 10) or current_score <= math.log1p(original) + math.log(3)):
        return None
    r = render(current)
    text = " ".join(x for x in (r["q"], r["title"], r["author"]) if x)
    return {"q": r["q"], "title": r["title"], "author": r["author"], "text": text, "hits": found, "hits_capped": found >= HIT_CAP, "original_hits": original}


def catalogue_counter(catalog: str):
    """count_hits for `catalog` ("all" or one installed key), straight from the FTS indexes."""
    import catalog_query
    import federation

    keys = federation.installed() if catalog == "all" else [catalog]
    paths = [federation.DATABASES[k] for k in keys if k in federation.DATABASES]

    def count(q, title, author, cap):
        expression = catalog_query.match_expression(q or "", title or "", author or "")
        if not expression:
            return 0
        total = 0
        for path in paths:
            if total >= cap:
                break
            try:
                conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
            except sqlite3.Error:
                continue
            try:
                table = _fts_table(conn)
                if not table:
                    continue
                total += conn.execute(f"SELECT count(*) FROM (SELECT 1 FROM \"{table}\" WHERE \"{table}\" MATCH ? LIMIT ?)", (expression, cap - total)).fetchone()[0]
            except sqlite3.Error:
                continue
            finally:
                conn.close()
        return min(total, cap)

    return count


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "build":
        build()
    else:
        print("usage: python spelling.py build")
