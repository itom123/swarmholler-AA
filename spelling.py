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

from symspellpy import SymSpell, Verbosity
from symspellpy.editdistance import DistanceAlgorithm, EditDistance

from data_home import data_root

ROOT = data_root()
DICTIONARY = Path(os.environ.get("SWARMHOLLER_SUGGEST_DICTIONARY", str(ROOT / "suggest_dictionary.txt")))
MAX_EDIT_DISTANCE = 2
PREFIX_LENGTH = 7
MIN_DOC = 2
MIN_COUNT = 20
MIN_LEN, MAX_LEN = 3, 24
HIT_CAP = 10000
TYPO_RATIO = 20
SWAP_PENALTY = math.log(5)
ASSOCIATION = 10
FIX_LIMIT = 6
SWAP_LIMIT = 12
FIRST_LETTER_COST = 1.5
STOPWORDS = {"the", "and", "for", "with", "from", "into", "that", "this", "les", "des", "der", "die", "das", "und", "von", "del", "los", "las", "une"}
_TOKEN = re.compile(r"[^\W_]+\*?")
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")

_state = {"symspell": None, "loading": False}
_state_lock = threading.Lock()


def normalize(word: str) -> str:
    decomposed = unicodedata.normalize("NFKD", word.casefold())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _fts_table(conn: sqlite3.Connection) -> str | None:
    row = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND sql LIKE '%fts5(%' ORDER BY name LIMIT 1").fetchone()
    return row[0] if row else None


def build(out: Path = DICTIONARY, log=print) -> dict:
    import federation

    started = time.monotonic()
    counts: dict[str, int] = {}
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
                    counts[term] = counts.get(term, 0) + doc
                    seen += 1
            log(f"{key}: {seen} terms ({time.monotonic() - started:.0f}s)")
        finally:
            conn.close()
    kept = sorted(((t, c) for t, c in counts.items() if c >= MIN_COUNT), key=lambda item: -item[1])
    tmp = out.with_suffix(".txt.building")
    with tmp.open("w", encoding="utf-8", newline="\n") as stream:
        for term, count in kept:
            stream.write(f"{term} {count}\n")
    os.replace(tmp, out)
    stats = {"words": len(kept), "seconds": round(time.monotonic() - started, 1), "bytes": out.stat().st_size}
    log(f"{out.name}: {stats}")
    return stats


def load(path: Path = DICTIONARY) -> SymSpell | None:
    symspell = SymSpell(
        max_dictionary_edit_distance=MAX_EDIT_DISTANCE,
        prefix_length=PREFIX_LENGTH,
        distance_comparer=EditDistance(DistanceAlgorithm.DAMERAU_OSA_FAST),
    )
    if not symspell.load_dictionary(str(path), term_index=0, count_index=1, separator=" ", encoding="utf-8"):
        return None
    with _state_lock:
        _state["symspell"] = symspell
    return symspell


def word_counter():
    symspell = _state["symspell"]
    if symspell is None:
        warm()
        return None
    return lambda word: symspell.words.get(normalize(word), 0)


def warm(path: Path = DICTIONARY) -> None:
    with _state_lock:
        if _state["symspell"] is not None or _state["loading"] or not path.is_file():
            return
        _state["loading"] = True

    def run():
        try:
            load(path)
        finally:
            with _state_lock:
                _state["loading"] = False

    threading.Thread(target=run, name="spelling-load", daemon=True).start()


def ready() -> SymSpell | None:
    with _state_lock:
        symspell = _state["symspell"]
    if symspell is None:
        warm()
    return symspell


def _plural_pair(a: str, b: str) -> bool:
    short, long_ = sorted((a, b), key=len)
    return long_ in (short + "s", short + "es")


def candidates(symspell: SymSpell, word: str) -> list[tuple[str, int, int, bool]]:
    own = symspell.words.get(word, 0)
    max_distance = 1 if len(word) <= 4 else MAX_EDIT_DISTANCE
    fixes, swaps = [], []
    for item in symspell.lookup(word, Verbosity.ALL, max_edit_distance=max_distance):
        if item.term == word or _plural_pair(word, item.term):
            continue
        cost = item.distance + (FIRST_LETTER_COST if item.term[:1] != word[:1] else 0)
        if item.count >= max(MIN_COUNT, own * TYPO_RATIO):
            fixes.append((item.term, cost, item.count, False))
        elif item.distance == 1 or (item.count >= own and len(word) >= 5):
            swaps.append((item.term, cost, item.count, True))
    swaps.sort(key=lambda swap: -swap[2])
    return fixes[:FIX_LIMIT] + swaps[:SWAP_LIMIT]


def _cased(template: str, word: str) -> str:
    if template.isupper() and len(template) > 1:
        return word.upper()
    if template[:1].isupper():
        return word[:1].upper() + word[1:]
    return word


def _alternatives(symspell: SymSpell, text: str):
    tokens = _TOKEN.findall(text or "")[:8]
    options = []
    for token in tokens:
        bare = token.rstrip("*")
        norm = normalize(bare)
        keep = [(token, 0, symspell.words.get(norm, 0), False)]
        acronym = bare.isupper() and len(bare) <= 6
        if not token.endswith("*") and not acronym and norm not in STOPWORDS and len(norm) >= MIN_LEN and norm.isalpha() and not _CJK.search(norm):
            for term, distance, count, is_swap in candidates(symspell, norm):
                keep.append((_cased(bare, term), distance, count, is_swap))
        options.append(keep)
    return tokens, options


def suggest(q: str, title: str, author: str, count_hits, symspell: SymSpell | None = None) -> dict | None:
    symspell = symspell or ready()
    if symspell is None:
        return None
    fields = {"q": q or "", "title": title or "", "author": author or ""}
    slots, tokens = [], {}
    for name, text in fields.items():
        toks, options = _alternatives(symspell, text)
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

    def score(choice) -> float:
        distance = sum(slots[n][2][k][1] for n, k in enumerate(choice))
        swaps = sum(1 for n, k in enumerate(choice) if k and slots[n][2][k][3])
        return math.log1p(hits(choice)) - 0.3 * distance - swaps * SWAP_PENALTY

    base = (0,) * len(slots)
    original = hits(base)
    current, current_score = base, math.log1p(original)

    fix_options = [[k for k, o in enumerate(opts) if k == 0 or not o[3]] for _, _, opts in slots]
    fix_combos = []
    for choice in product(*fix_options):
        if any(choice):
            distance = sum(slots[n][2][k][1] for n, k in enumerate(choice))
            weight = sum(math.log1p(slots[n][2][k][2]) for n, k in enumerate(choice) if k)
            fix_combos.append((distance, -weight, choice))
    fix_combos.sort()
    for _distance, _weight, choice in fix_combos[:8]:
        if hits(choice) > 0 and score(choice) > current_score:
            current, current_score = choice, score(choice)
            if hits(choice) >= HIT_CAP:
                break

    if current != base or original <= 5:
        for _round in range(2):
            best_trial = None
            for n, (_name, _i, opts) in enumerate(slots):
                if current[n]:
                    continue
                for k in [k for k, opt in enumerate(opts) if k and opt[3]]:
                    trial = current[:n] + (k,) + current[n + 1:]
                    if hits(trial) > 0 and score(trial) > (best_trial[1] if best_trial else current_score):
                        best_trial = (trial, score(trial))
            if best_trial is None:
                break
            current, current_score = best_trial
    elif 2 <= len(slots) <= 4 and original < 5000:
        best = None
        for n, (_name, _i, opts) in enumerate(slots):
            if len(normalize(opts[0][0].rstrip("*"))) < 4:
                continue
            own = max(1, opts[0][2])
            for k in [k for k, opt in enumerate(opts) if k and opt[3] and len(opt[0]) >= 4][:4]:
                trial = current[:n] + (k,) + current[n + 1:]
                found = hits(trial)
                if found < max(20, original / 2):
                    continue
                ratio = (found / max(1, opts[k][2])) / ((original + 1) / own)
                if ratio >= ASSOCIATION and (best is None or ratio > best[1]):
                    best = (trial, ratio)
        if best:
            current, current_score = best[0], math.inf

    if current == base:
        return None
    found = hits(current)
    if original and current_score != math.inf and (found < max(3 * original, original + 10) or current_score <= math.log1p(original) + math.log(3)):
        return None
    r = render(current)
    text = " ".join(x for x in (r["q"], r["title"], r["author"]) if x)
    return {"q": r["q"], "title": r["title"], "author": r["author"], "text": text, "hits": found, "hits_capped": found >= HIT_CAP, "original_hits": original}


def catalogue_counter(catalog: str):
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
