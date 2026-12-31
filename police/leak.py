from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence

WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?|\d+")
SIGN = re.compile(r"[\u0e00-\u0e7f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff]")
PLACES = {"text": "book text", "title": "book title", "author": "book author", "filename": "book file name"}
TEXT_WORDS, TEXT_SIGNS = 6, 12
NAME_WORDS, NAME_SIGNS, NAME_LETTERS, USUAL_LETTERS = (2, 3), (4, 12), 8, 4


def plain(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold()


def has_run(text: Sequence[str], secret: Sequence[str], least: int) -> bool:
    wanted = {tuple(secret[at:at + least]) for at in range(len(secret) - least + 1)}
    return bool(wanted) and any(tuple(text[at:at + least]) in wanted for at in range(len(text) - least + 1))


def least_of(secret: Sequence[str], bounds: tuple[int, int]) -> int:
    return max(bounds[0], min(bounds[1], len(secret)))


def leaks(text: str, secrets: Iterable[str]) -> list[str]:
    text = plain(text)
    words, signs, found = WORD.findall(text), SIGN.findall(text), set()
    for known in secrets:
        kind, _, secret = known.partition(": ")
        secret = plain(secret).strip()
        own_words, own_signs = WORD.findall(secret), SIGN.findall(secret)
        if kind == "filename":
            is_there = sum(map(str.isalpha, secret)) >= NAME_LETTERS and secret in text
        elif kind == "text":
            is_there = has_run(words, own_words, TEXT_WORDS) or has_run(signs, own_signs, TEXT_SIGNS)
        else:
            is_usual = kind == "title" and len(own_words) == 2 and min(map(len, own_words)) < USUAL_LETTERS
            is_there = not is_usual and has_run(words, own_words, least_of(own_words, NAME_WORDS)) or has_run(signs, own_signs, least_of(own_signs, NAME_SIGNS))
        if is_there:
            found.add(kind)
    return [place for kind, place in PLACES.items() if kind in found]
