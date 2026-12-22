"""Chicago Manual of Style (18th ed.) clean-up for catalogue metadata.

Applied by the enrichment worker to every suggestion (model or local) before a member sees it, so
titles, names and publishers come out in one consistent, CMOS-grounded form. Deliberately small:
it changes capitalization, spacing and a few well-defined parts of names, never spelling.

Rules implemented (CMOS 18):
- §8.160 title case for English titles: capitalize first/last words of title and subtitle and all
  major words; lowercase articles, prepositions of fewer than five letters, and/but/for/or/nor,
  "to" and "as". §8.162: hyphenated compounds capitalize later elements except those small words.
- §11.8 titles in other languages use sentence case under that language's conventions. Proper
  nouns cannot be recovered safely here, so their case is left to the model; only the first
  letter of title and subtitle is ensured.
- §8.166 a subtitle always begins with a capital and is separated from the title by a colon;
  §8.167 only capitalization and title/subtitle punctuation may change, spelling is preserved.
- §10.14 initials standing for given names take a period and a space ("P. D. James").
- §14.33 publisher names drop an initial "The" and "Inc.", "Ltd.", "S.A.", "Co.", "& Co.",
  "Publishing Co." and the like; "Books", "Press", "Sons" are kept. §14.34 "&"/"and" kept as given.
"""
from __future__ import annotations

import re
from typing import Any

# §8.160 rules 2-5: articles, short prepositions, coordinating conjunctions, "to", "as".
# Particles that are often adverbs (up, out, off, down, over) are left capitalized: §8.160 rule 3
# capitalizes them when used adverbially, and guessing wrongly there is the more visible error.
_SMALL = {
    "a", "an", "the",
    "and", "but", "for", "or", "nor",
    "as", "to",
    "at", "by", "in", "of", "on", "per", "via", "from", "into", "onto", "upon", "with", "unto", "till", "amid",
    "vs.", "vs", "v.",
}
# §8.160 rule 6: name particles lowercased in text.
_PARTICLES = {"de", "von", "van", "der", "den", "du", "da", "di", "del", "della"}
_ENGLISH_HINTS = {"the", "of", "and", "a", "an", "to", "in", "for", "on", "with", "from", "how", "what", "why", "is", "are", "my", "your", "guide", "introduction", "history", "theory", "book"}
_ROMAN = re.compile(r"^(?=[MDCLXVI])M{0,4}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})$")
_WORD_CORE = re.compile(r"^([^\w]*)(.*?)([^\w.]*)$", re.UNICODE)


def _latin_letters(text: str) -> list[str]:
    return [ch for ch in text if ch.isalpha() and ord(ch) < 0x250]


def _is_all_caps(text: str) -> bool:
    letters = _latin_letters(text)
    return len(letters) >= 3 and all(ch.isupper() for ch in letters)


def is_english(text: str, language: str | None) -> bool:
    lang = (language or "").strip().lower()
    if lang:
        return lang.startswith("en") or lang in ("english", "eng")
    letters = [ch for ch in text if ch.isalpha()]
    if not letters or any(ord(ch) > 0x24F for ch in letters):
        return False  # non-Latin script: no case to apply
    if any(ord(ch) > 0x7F for ch in letters):
        return False  # accented Latin letters suggest another language
    words = re.findall(r"[A-Za-z']+", text.lower())
    return len(words) <= 3 or any(w in _ENGLISH_HINTS for w in words)


def _cap_first(word: str) -> str:
    for i, ch in enumerate(word):
        if ch.isalpha():
            return word[:i] + ch.upper() + word[i + 1:]
    return word


def _keep_as_is(core: str, all_caps_title: bool) -> bool:
    if any(ch.isdigit() for ch in core) or "@" in core or "://" in core:
        return True
    if _ROMAN.match(core.upper()) and core.isupper() and len(core) > 1:
        return True  # Roman numerals stay uppercase
    if all_caps_title:
        return False
    letters = [ch for ch in core if ch.isalpha()]
    if len(letters) >= 2 and all(ch.isupper() for ch in letters):
        return True  # acronym: NASA, DNA, UK
    return any(ch.isupper() for ch in core[1:])  # internal capital: iPhone, McCarthy, eBay


def _case_word(word: str, *, first: bool, last: bool, all_caps_title: bool) -> str:
    m = _WORD_CORE.match(word)
    lead, core, trail = (m.group(1), m.group(2), m.group(3)) if m else ("", word, "")
    if not core:
        return word
    if _keep_as_is(core, all_caps_title):
        return word
    if all_caps_title:
        core = core.lower()
    parts = core.split("-")
    out = []
    for i, part in enumerate(parts):
        low = part.lower()
        boundary = (first and i == 0) or (last and i == len(parts) - 1)
        if i == 0:
            if not boundary and low in _SMALL and len(parts) == 1:
                out.append(low)
            elif not boundary and low in _PARTICLES and len(parts) == 1:
                out.append(low)
            else:
                out.append(_cap_first(part))
        else:  # §8.162: later elements capitalized unless small words
            inner = i < len(parts) - 1  # "Under-the-Counter", but "Lying-In" (§8.162 examples)
            out.append(low if (low in _SMALL and inner) else _cap_first(part))
    return lead + "-".join(out) + trail


def title_case(text: str) -> str:
    """CMOS 18 §8.160/§8.162 title case for one title or subtitle segment."""
    all_caps = _is_all_caps(text)
    tokens = text.split(" ")
    words = [i for i, t in enumerate(tokens) if t]
    result = list(tokens)
    restart = True  # first word of the title, or after a colon / question mark / exclamation
    for n, i in enumerate(words):
        last = n == len(words) - 1 or tokens[words[n]].endswith(":")
        double = n > 0 and tokens[words[n - 1]].endswith((";", ",")) and tokens[i].lower().strip(",") == "or"
        if double:  # §8.169 double title: "or" stays lowercase, the next word starts a title
            result[i] = tokens[i].lower()
            restart = True
            continue
        result[i] = _case_word(tokens[i], first=restart, last=last, all_caps_title=all_caps)
        restart = tokens[i].endswith((":", "?", "!"))
    return " ".join(result)


def _tidy(text: Any) -> str | None:
    if text is None:
        return None
    value = re.sub(r"\s+", " ", str(text)).strip()
    value = value.strip(" ,;")
    # A closing period is not part of a title (keep it on an abbreviation such as "Inc." or "U.S.").
    if value.endswith(".") and not re.search(r"(\b[A-Za-z]\.|\b(?:Inc|Ltd|Co|Jr|Sr|St|Vol|No|Ed|Eds|etc)\.)$", value):
        value = value[:-1].rstrip()
    return value or None


def _style_segment(text: str | None, english: bool) -> str | None:
    if not text:
        return text
    if english:
        return title_case(text)
    if _is_all_caps(text):
        return text  # proper nouns unknown in another language; leave for the reader
    return _cap_first(text)  # §11.8 / §8.166: first word capitalized


def style_title(title: Any, subtitle: Any = None, language: str | None = None) -> tuple[str | None, str | None]:
    """Return (title, subtitle) per CMOS 18 §8.160, §8.166, §8.167, §11.8."""
    title, subtitle = _tidy(title), _tidy(subtitle)
    if title and not subtitle and ": " in title:
        head, _, tail = title.partition(": ")
        if head.strip() and tail.strip():
            title, subtitle = head.strip(), tail.strip()
    if title and subtitle:
        title = title.rstrip(":").rstrip()
        if title.lower().endswith(": " + subtitle.lower()):
            title = title[: -(len(subtitle) + 2)].rstrip()
    english = is_english(" ".join(x for x in (title, subtitle) if x), language)
    return _style_segment(title, english), _style_segment(subtitle, english)


_LIFE_DATES = re.compile(r"[,\s]*\(?\b(?:b\.|d\.|fl\.)?\s*\d{3,4}\s*[-–—]\s*(?:\d{3,4})?\)?\s*$|[,\s]*\(?\b(?:b\.|d\.|fl\.)\s*\d{3,4}\)?\s*$")
_ROLES = re.compile(r"[,\s]*(?:\((?:eds?\.?|editors?|trans\.?|translators?|comp\.?|ill\.?)\)|,?\s+(?:eds?\.|editors?|trans\.|translator))\s*$", re.I)
_SUFFIX = re.compile(r"^(?:Jr\.?|Sr\.?|II|III|IV)$")


def _looks_inverted(family: str, given: str) -> bool:
    """"Family, Given" catalogue order: short name-like parts, not "Organisation, Place"."""
    fam, giv = family.split(), given.split()
    if not (1 <= len(fam) <= 2 and 1 <= len(giv) <= 3):
        return False
    words = fam + giv
    return all(re.fullmatch(r"[A-Za-zÀ-ɏ][\w'’.-]*", w) for w in words) and not any(w.lower() in ("press", "books", "university", "institute", "inc", "ltd") for w in words)


def _name_word(word: str, first: bool) -> str:
    low = word.lower()
    if not first and low in _PARTICLES:
        return low
    pieces = re.split(r"([-'’])", low)
    out = "".join(p if p in "-'’" else _cap_first(p) for p in pieces)
    if out.startswith("Mc") and len(out) > 2:
        out = "Mc" + _cap_first(out[2:])
    return out


def style_author(name: Any) -> str | None:
    """One personal name: natural order, CMOS 18 §10.14 initials, sensible case."""
    value = _tidy(name)
    if not value:
        return None
    value = re.sub(r"\s*\betc\.?$", "", value).strip(" ,")
    for _ in range(2):
        value = _ROLES.sub("", value).strip(" ,")
        value = _LIFE_DATES.sub("", value).strip(" ,")
    parts = [p.strip() for p in value.split(",") if p.strip()]
    if len(parts) == 2 and not _SUFFIX.match(parts[1]) and _looks_inverted(parts[0], parts[1]):
        value = f"{parts[1]} {parts[0]}"  # "Adams, Douglas" -> "Douglas Adams"; "Le Guin, Ursula K."
    elif len(parts) == 3 and _SUFFIX.match(parts[2]):
        value = f"{parts[1]} {parts[0]} {parts[2]}"
    # §10.14: "J.R.R." / "J R R" / "W" -> "J. R. R." / "W."
    value = re.sub(r"\b([A-Z])\.(?=[A-Z]\b|[A-Z]\.)", r"\1. ", value)
    tokens = value.split()
    tokens = [f"{t.upper()}." if re.fullmatch(r"[A-Za-z]", t) and len(tokens) > 1 else t for t in tokens]
    value = " ".join(tokens)
    letters = _latin_letters(value)
    if letters and (all(ch.isupper() for ch in letters) or all(ch.islower() for ch in letters)):
        value = " ".join(_name_word(t, i == 0) if not re.fullmatch(r"[A-Za-z]\.", t) else t.upper() for i, t in enumerate(value.split()))
    return value or None


def style_authors(names: Any) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for name in names or []:
        styled = style_author(name)
        if styled and styled.lower() not in seen:
            seen.add(styled.lower())
            out.append(styled)
    return out


_CORPORATE = re.compile(r"(?:,?\s+(?:&|and)\s+Co\.?|,?\s+Publishing\s+(?:Co\.?|Company)|,?\s+(?:Inc|Ltd|Limited|LLC|L\.L\.C|Corp|Corporation|Co|Company|GmbH|S\.A|S\.A\.S|PLC|Pty)\.?)$", re.I)


def style_publisher(name: Any) -> str | None:
    """CMOS 18 §14.33: drop an initial "The" and corporate suffixes; keep Books/Press/Sons."""
    value = _tidy(name)
    if not value:
        return None
    for _ in range(3):
        stripped = _CORPORATE.sub("", value).strip(" ,")
        if stripped == value or not stripped:
            break
        value = stripped
    if re.match(r"^the\s+\S", value, re.I) and is_english(value, None):
        value = value[4:].lstrip()
    letters = _latin_letters(value)
    if letters and (all(ch.isupper() for ch in letters) or all(ch.islower() for ch in letters)) and is_english(value, None):
        value = title_case(value)
    return value or None


def apply(payload: dict) -> dict:
    """Return a copy of an enrichment payload with Chicago-style title, names and publisher."""
    result = dict(payload)
    language = result.get("language")
    title, subtitle = style_title(result.get("title"), result.get("subtitle"), language)
    result["title"], result["subtitle"] = title, subtitle
    result["authors"] = style_authors(result.get("authors"))
    result["publisher"] = style_publisher(result.get("publisher"))
    if result.get("journal_name"):
        journal, _ = style_title(result.get("journal_name"), None, language)
        result["journal_name"] = journal
    return result
