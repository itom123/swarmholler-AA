from __future__ import annotations

import re
from collections import Counter

SPARE_PAGES = 3
EDGE_WORDS = 8
FULL_PAGE_WORDS = 60
_RANGE = re.compile(r"\s*(\d{1,5})\s*[-‐-―]\s*(\d{1,5})\s*")


def ends(pages) -> tuple[int, int] | None:
    found = _RANGE.fullmatch(str(pages or ""))
    if not found:
        return None
    first, last = found.groups()
    if len(last) < len(first):
        last = first[:len(first) - len(last)] + last
    return (int(first), int(last)) if int(last) >= int(first) else None


def is_printed(pages, text: str) -> bool:
    first, last = _RANGE.fullmatch(str(pages)).groups()
    return re.search(rf"(?<!\d){first}\s*[-‐-―]\s*{last}(?!\d)", text) is not None


def edge(page: str) -> dict:
    words = page.split()
    numbers = [int(number) for number in re.findall(r"(?<!\d)\d{1,5}(?!\d)", " ".join([*words[:EDGE_WORDS], "|", *words[-EDGE_WORDS:]]))]
    return {"numbers": numbers, "full": len(words) >= FULL_PAGE_WORDS}


def first_number(page_count: int | None, last_pages: list[dict]) -> int | None:
    for numbers_on_a_page in (2, 1):
        starts = Counter(number + numbers_on_a_page * (back - (page_count or 0) + 1) for back, page in enumerate(reversed(last_pages)) for number in set(page["numbers"]))
        if agreed := [start for start, times in starts.items() if times >= 2 and start > 0]:
            return min(agreed)
    return None


def is_cut_short(pages, page_count: int | None, text: str) -> bool:
    known = ends(pages)
    return bool(known and page_count) and known[1] - known[0] + 1 < page_count - SPARE_PAGES and not is_printed(pages, text)


def from_last_page(first: int, page_count: int, last_pages: list[dict]) -> str | None:
    unnumbered = 0
    for back, page in enumerate(reversed(last_pages)):
        expected = first + page_count - 1 - back
        fitting = [number for number in page["numbers"] if expected - SPARE_PAGES < number <= expected]
        if fitting:
            return f"{first}-{max(fitting) + unnumbered}"
        unnumbered += page["full"]
    return None
