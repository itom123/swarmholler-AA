from __future__ import annotations

import functools
import re
import unicodedata

SMALL_WORDS = frozenset(
    "a an and as at by for from in into is its of on or the to with und der die das des den dem ein eine zur zum im von et le la les l un une du de des en dans au aux "
    "el los las y del al por para con una il lo gli i e di da della dei delle nel".split())
HANGUL = r"\uac00-\ud7af"
EAST = re.compile(rf"[\u3040-\u30ff\u3400-\u9fff{HANGUL}]")
WORD = re.compile(r"[^\W_]+\*?")
YEAR = re.compile(r"(?<!\d)(1[4-9]\d\d|20\d\d)(?!\d)")
VOLUME = re.compile(r"\b(?:vol(?:ume)?s?|band|bd|tome|tomo|teil|part|book|livre|libro|t|v|pt)\.?\s*([0-9]{1,3}|[ivx]{1,5})\b|第?\s*([0-9一二三四五六七八九十]{1,3})\s*[卷册巻冊권輯辑]|([上中下])[卷册巻冊]|[(（]([0-9]{1,2}|[上中下])[)）]", re.I)
MAIN_TITLE = re.compile(r"[:;,.=(\[/：；，。（［【〔·]| [-–—] ")
COMPANION = re.compile(r"\b(documentary collection|(?:study|readers?|teachers?|students?|instructors?) (?:guide|manual|companion|edition)|work ?book|source ?book|solutions?(?: manual)?|answer key|test bank)\b")
TONGUES = {
    "english": "en", "german": "de", "deutsch": "de", "french": "fr", "spanish": "es", "italian": "it", "portuguese": "pt", "dutch": "nl", "russian": "ru", "chinese": "zh", "japanese": "ja", "korean": "ko",
    "polish": "pl", "latin": "la", "greek": "el", "turkish": "tr", "arabic": "ar", "hebrew": "he", "czech": "cs", "hungarian": "hu", "swedish": "sv", "danish": "da", "norwegian": "no", "finnish": "fi", "ukrainian": "uk",
    "eng": "en", "ger": "de", "deu": "de", "fre": "fr", "fra": "fr", "spa": "es", "ita": "it", "rus": "ru", "chi": "zh", "zho": "zh", "jpn": "ja", "kor": "ko", "other": "", "und": "", "unknown": "", "mul": ""}
LATIN_NUMBERS = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9", "x": "10"}


def plain(text: str) -> str:
    letters = unicodedata.normalize("NFKD", str(text or "")).casefold()
    return unicodedata.normalize("NFC", "".join(mark for mark in letters if unicodedata.category(mark) != "Mn"))


@functools.lru_cache(maxsize=20_000)
def words_in(text: str) -> tuple[str, ...]:
    return tuple(WORD.findall(plain(text)))


def names_in(author: str) -> frozenset[str]:
    return frozenset(word for word in words_in(author) if len(word) > 2 or EAST.search(word))


def volume_of(title: str) -> str:
    found = VOLUME.search(title)
    sign = next((part for part in found.groups() if part), "").lower() if found else ""
    return LATIN_NUMBERS.get(sign, sign)


def companion_of(title: str) -> str:
    found = COMPANION.search(plain(title).replace("'", "").replace("\u2019", ""))
    return found[1].replace(" ", "") if found else ""


def said_once(author: str) -> str:
    family, comma, rest = str(author or "").partition(",")
    names = words_in(rest)
    return rest.strip() if comma and family.strip() and len(names) > 1 and names[-len(words_in(family)):] == words_in(family) else author


def main_title(title: str, author: str = "") -> str:
    parts = [words for part in MAIN_TITLE.split(title) if (words := words_in(part))]
    makers = frozenset(words_in(author))
    first = next((words for words in parts if not makers.issuperset(words)), None) or words_in(title)
    return " ".join(word for word in first if word not in SMALL_WORDS) or " ".join(first)


def tongue_of(text: str) -> str:
    part = str(text or "").strip().lower().split("-")[0]
    return TONGUES.get(part, part)
