from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from functools import lru_cache
from typing import NamedTuple

FOLDING = "1"
SNIPPET = 160
WORD, HAN, HANGUL = "word", "han", "hangul"
VOICED = "\u3099\u309a"
HAN_RANGES = (
    (0x3005, 0x3007), (0x3041, 0x309F), (0x30A1, 0x30FF), (0x3105, 0x312F), (0x31A0, 0x31BF), (0x31F0, 0x31FF),
    (0x3400, 0x4DBF), (0x4E00, 0x9FFF), (0xF900, 0xFAFF), (0x20000, 0x3FFFF),
)
HANGUL_RANGES = ((0x1100, 0x11FF), (0x3131, 0x318E), (0xA960, 0xA97F), (0xAC00, 0xD7FF))
ACCENT_RANGES = ((0x0300, 0x036F), (0x1AB0, 0x1AFF), (0x1DC0, 0x1DFF), (0x20D0, 0x20FF), (0xFE00, 0xFE2F))


class Flat(NamedTuple):
    text: str
    places: list[int]


def _within(char: str, ranges: tuple[tuple[int, int], ...]) -> bool:
    return any(first <= ord(char) <= last for first, last in ranges)


@lru_cache(maxsize=65536)
def kind_of(char: str) -> str:
    if unicodedata.category(char)[0] not in "LNM":
        return ""
    if _within(char, HAN_RANGES):
        return HAN
    return HANGUL if _within(char, HANGUL_RANGES) else WORD


@lru_cache(maxsize=65536)
def _letters(char: str) -> tuple[tuple[str, str], ...] | None:
    if unicodedata.category(char) == "Cf" or _within(char, ACCENT_RANGES):
        return ()
    found = []
    for one in unicodedata.normalize("NFKC", char).casefold():
        kind = kind_of(one)
        if kind == WORD:
            found += [(bare, WORD) for bare in unicodedata.normalize("NFKD", one) if kind_of(bare) and not _within(bare, ACCENT_RANGES)]
        elif kind:
            found.append((one, kind))
    return tuple(found) or None


def clean(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    for ending in ("\r\n", "\r", "\u2028", "\u2029"):
        text = text.replace(ending, "\n")
    kept = "".join(char for char in text if char in "\n\t" or unicodedata.category(char) not in ("Cc", "Cs"))
    return "\n".join(line.rstrip() for line in kept.split("\n")).strip()


def folded(text: str) -> str:
    return unicodedata.normalize("NFKC", clean(text)).casefold()


def flat(text: str) -> Flat:
    said: list[str] = []
    places: list[int] = []
    last, gap = "", ""
    for at, char in enumerate(text):
        found = _letters(char)
        if found is None:
            gap = "space" if char.isspace() and gap != "break" else "break"
            continue
        for one, kind in found:
            if one in VOICED and said and last == HAN:
                whole = unicodedata.normalize("NFC", said[-1] + one)
                said[-1] = whole if len(whole) == 1 else said[-1]
                continue
            is_other = kind != last and WORD in (kind, last)
            is_bridged = gap == "space" and kind == last == HAN
            if said and (is_other or gap and not is_bridged):
                said.append(" ")
                places.append(at)
            said.append(one)
            places.append(at)
            last, gap = kind, ""
    return Flat("".join(said), places)


def terms(query: str) -> list[str]:
    return list(dict.fromkeys(run for part in clean(query).split() for run in flat(part).text.split()))


def match(wanted: Sequence[str]) -> str:
    said = []
    for term in wanted:
        if kind_of(term[0]) == WORD or len(term) == 1:
            said.append(f'"{term}"*')
        else:
            said.append('"' + " ".join(term[at:at + 2] for at in range(len(term) - 1)) + '"')
    return " AND ".join(said)


@lru_cache(maxsize=4096)
def runs(text: str) -> str:
    return f" {flat(text).text}"


def holds(said: str, wanted: Sequence[str]) -> bool:
    return all((f" {term}" if kind_of(term[0]) == WORD else term) in said for term in wanted)


def _first_place(text: str, wanted: Sequence[str]) -> int:
    seen, found = flat(text), []
    for term in wanted:
        at = seen.text.find(term)
        while at > 0 and kind_of(term[0]) == WORD and seen.text[at - 1] != " ":
            at = seen.text.find(term, at + 1)
        if at >= 0:
            found.append(seen.places[at])
    return min(found, default=0)


def snippet(text: str, wanted: Sequence[str] = ()) -> str:
    if len(text) <= SNIPPET:
        return text
    start = max(0, min(_first_place(text, wanted) - SNIPPET // 3, len(text) - SNIPPET)) if wanted else 0
    end = min(len(text), start + SNIPPET)
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")
