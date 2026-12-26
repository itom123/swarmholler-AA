from __future__ import annotations

import re
import unicodedata

EXCERPT = "excerpt"
_FILE_END = re.compile(r"(?i)\.(?:pdf|epub|mobi|azw3|djvu|docx?|txt|fb2)(?:\s+copy)?(?=$|[\s(\[_-])")
_COPY = re.compile(r"(?:\s*[-_]?\s*\((?:\d{1,2}|[Cc]opy(?:\s*\d{1,2})?)\)|(?<=[)\]])\s*[-_]?\s*\d{1,2}|\s*[-_]\s*[Cc]opy(?:\s+\d{1,2})?|\s+[Cc]opy\s+\d{1,2}|(?<=\w)\s+copy)\s*$")
_SITE = r"z-?lib(?:rary)?(?:\.\w{2,3})?|libgen(?:[. ]\w{2,3})?|pdf\s?drive(?:\.com)?|anna[’'_]?s archive|1lib(?:\.\w{2,3})?|b-ok(?:\.\w{2,3})?"
_SITE_END = re.compile(rf"(?i)\s*(?:[(\[]\s*(?:{_SITE})\s*[)\]]|[-_–—]\s*(?:{_SITE}))\s*$")
_PART = re.compile(r"(?i)\s*[(\[]\s*(?:selected (?:pages|chapters|readings)|(?:an? )?(?:excerpts?|extracts?)(?: from[^()\[\]]*)?|(?:chapters?|chs?\.|pages?|pp?\.)\s*[\divxlc][\divxlc\s,&–-]*)\s*[)\]]\s*$")


def folded(value: str) -> str:
    text = unicodedata.normalize("NFKD", value).casefold()
    return "".join(mark for mark in text if not unicodedata.combining(mark))


def _names(value: str) -> list[str]:
    return re.findall(r"[^\W\d_]{2,}", folded(value))


def _is_author(value: str, authors: list[str]) -> bool:
    said = set(_names(value))
    return bool(said) and any(_names(name) and _names(name)[-1] in said and said <= {*_names(name), *(part[0] for part in _names(name))} for name in authors)


def without_author(title: str, authors: list[str]) -> str:
    for pattern in (r"\s*\(([^()]{2,80})\)$", r"(?i)\s+by\s+([^()]{2,80})$"):
        found = re.search(pattern, title)
        if found and _is_author(found.group(1), authors):
            left = title[:found.start()].strip(" -_–—,")
            return left if _names(left) and not _is_author(left, authors) else title
    for name in authors:
        parts = name.split()
        if len(parts) < 2:
            continue
        first, last = re.escape(" ".join(parts[:-1])), re.escape(parts[-1])
        found = re.match(rf"(?i)(?:{last},\s*{first}|{last},|{first}\s+{last}\s+[-–—])\s*[-–—]?\s*(?=\S)", title)
        if found and len(title) - found.end() >= 3:
            return title[found.end():].strip(" -_–—,")
    return title


def plain(title: str | None, authors: list[str] | None = None) -> tuple[str, bool]:
    text, is_part = re.sub(r"\s+", " ", str(title or "")).strip(), False
    while True:
        shorter = _SITE_END.sub("", _COPY.sub("", _FILE_END.sub("", text))).strip()
        if part := _PART.search(shorter):
            shorter, is_part = shorter[:part.start()].strip(), True
        shorter = without_author(shorter, authors or []) or shorter
        if not shorter or shorter == text:
            return text, is_part
        text = shorter
