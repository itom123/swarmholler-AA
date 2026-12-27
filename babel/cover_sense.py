from __future__ import annotations

import json
import math
import re
from collections import Counter
from functools import cache
from pathlib import Path
from statistics import median
from typing import NamedTuple

MODEL = Path(__file__).resolve().parent / "cover_model.json"
SURE = 0.7
VERY_SURE = 0.99
GLANCE = 160
STUDY = 480

SIGNS = {
    "archive": re.compile(r"jstor|author\(s\)|source:|published by|stable url|terms of use|trusted digital"),
    "address": re.compile(r"https?://|www\.|doi\.|doi:"),
    "rights": re.compile(r"copyright|©|all rights|isbn|library of congress|first published"),
    "article": re.compile(r"abstract|keywords|introduction|vol\.|no\. \d|pp\.|journal"),
}
AGAINST_INSIDE = ("white", "colour", "strength", "top", "variety", "across", "dark")
MOST_PAGES = 400

WHITE, BLACK = 238, 60
STRIP = (
    "375000000000045033320000000000004004000614000041",
    "675757608765856868768057912907787778767618686877",
    "996586608596866875887077845806666666866616959488",
    "213333204122422435224043512407322223324205151522",
    "000000000000000000000000000001000000000000000000",
    "000000000023320000000003200057565401202023000000",
    "000008677276876367777655667167687817777856810000",
    "000007767255775077638654564177675717766965810000",
)
STRIP_FIT = 0.75
STRIP_FROM = 0.8
STRIP_GAP = 0.045
BRIGHT = 150
LINE_GAP = 12
FLAT = 26
SOLID = 0.9
LEAST_SHARE = 0.1
SHAPES = (0.5, 1.45)
WIDE = 1.15
EMPTY = 0.85
TEXT_WHITE = 0.5
TEXT_ROWS = 0.7


class Box(NamedTuple):
    left: float
    top: float
    right: float
    bottom: float


Rows = list[bytes]


def light(red: int, green: int, blue: int) -> float:
    return (3 * red + 6 * green + blue) / 10


def seen(width: int, height: int, rows: Rows) -> dict[str, float]:
    whole = width * height
    white = dark = colour = strength = 0
    tones: Counter = Counter()
    tone = []
    for row in rows:
        line = []
        for at in range(0, width * 3, 3):
            red, green, blue = row[at], row[at + 1], row[at + 2]
            most, least = max(red, green, blue), min(red, green, blue)
            value = light(red, green, blue)
            line.append(value)
            white += least >= WHITE
            dark += value < BLACK
            colour += most - least > 40
            strength += most - least
            tones[red >> 5, green >> 5, blue >> 5] += 1
        tone.append(line)
    common = [count for _, count in tones.most_common(3)]
    edge = max(1, width // 40)

    def paper(values: list[float]) -> float:
        return sum(value >= WHITE for value in values) / len(values)

    inked = [sum(value < 140 for value in line) / width for line in tone]
    rows_used = [y for y, share in enumerate(inked) if share > 0.01]
    columns_used = [x for x in range(width) if sum(line[x] < 200 for line in tone) / height > 0.01]
    return {
        "white": white / whole,
        "dark": dark / whole,
        "colour": colour / whole,
        "strength": strength / whole / 255,
        "top": common[0] / whole,
        "top_three": sum(common) / whole,
        "tones": len(tones),
        "variety": -sum(count / whole * math.log2(count / whole) for count in tones.values()),
        "across": sum(abs(line[x] - line[x - 1]) > 28 for line in tone for x in range(1, width)) / whole,
        "down": sum(abs(tone[y][x] - tone[y - 1][x]) > 28 for y in range(1, height) for x in range(width)) / whole,
        "paper_top": paper([value for line in tone[:edge] for value in line]),
        "paper_bottom": paper([value for line in tone[-edge:] for value in line]),
        "paper_left": paper([line[x] for line in tone for x in range(edge)]),
        "paper_right": paper([line[x] for line in tone for x in range(width - edge, width)]),
        "text_rows": sum(0.04 < share < 0.6 for share in inked) / height,
        "lines_seen": sum((inked[y] > 0.05) != (inked[y - 1] > 0.05) for y in range(1, height)) / height,
        "ink_height": (rows_used[-1] - rows_used[0]) / height if rows_used else 0,
        "ink_width": (columns_used[-1] - columns_used[0]) / width if columns_used else 0,
    }


def said(count: int, text: str) -> dict[str, float]:
    low = text.lower()
    words = re.findall(r"\w+", text)
    lines = [line for line in text.splitlines() if line.strip()]
    return {
        "letters": count,
        "words": len(words),
        "lines": len(lines),
        "longest_line": max((len(line) for line in lines), default=0),
        "small_words": sum(word.islower() for word in words) / max(1, len(words)),
        **{name: float(bool(sign.search(low))) for name, sign in SIGNS.items()},
    }


def pictured(width: float, height: float, boxes: list[tuple[float, float, float, float]]) -> dict[str, float]:
    inside = [max(0, min(width, right) - max(0, left)) * max(0, min(height, top) - max(0, bottom)) / (width * height) for left, bottom, right, top in boxes]
    past = [(right - left) / width for left, _, right, _ in boxes] + [(top - bottom) / height for _, bottom, _, top in boxes]
    return {"shape": width / height, "width": width, "pictures": len(boxes), "largest": max(inside, default=0), "past_edge": max(past, default=0)}


def signals(page: dict[str, float], inside: list[dict[str, float]], pages: int) -> list[float]:
    usual = {name: median(other[name] for other in inside) if inside else page[name] for name in AGAINST_INSIDE}
    return [*(page[name] for name in model()["names"]), *(page[name] - usual[name] for name in AGAINST_INSIDE), min(pages, MOST_PAGES)]


@cache
def model() -> dict:
    return json.loads(MODEL.read_text(encoding="utf-8"))


def chance(values: list[float]) -> float:
    total = model()["start"]
    for signal, border, less, more, result in model()["trees"]:
        at = 0
        while signal[at] >= 0:
            at = less[at] if values[signal[at]] <= border[at] else more[at]
        total += result[at]
    return 1 / (1 + math.exp(-total))


def two_lines(tone: list[list[float]]) -> tuple[int, int, int, int] | None:
    height, first = len(tone), int(len(tone) * STRIP_FROM)
    is_used = [y >= first and any(value > BRIGHT for value in line) for y, line in enumerate(tone)]
    ends = []
    y = height - 1
    for wanted in (False, True, False, True):
        while y >= first and is_used[y] == wanted:
            y -= 1
        ends.append(y)
    below, between, above, over = ends
    if over < first or between - above > LINE_GAP:
        return None
    used = [x for x in range(len(tone[0])) if any(tone[y][x] > BRIGHT for y in range(over + 1, below + 1))]
    return used[0], over + 1, used[-1] + 1, below + 1


def fit(one: list[float], other: list[float]) -> float:
    a, b = sum(one) / len(one), sum(other) / len(other)
    spread = math.sqrt(sum((x - a) ** 2 for x in one) * sum((y - b) ** 2 for y in other))
    return sum((x - a) * (y - b) for x, y in zip(one, other)) / spread if spread else 0


def without_strip(rows: Rows, box: Box) -> Box:
    tone = [[light(*row[at:at + 3]) for at in range(0, len(row), 3)] for row in rows]
    found = two_lines(tone)
    if not found:
        return box
    left, top, right, bottom = found
    across, down = len(STRIP[0]), len(STRIP)
    cells = []
    for j in range(down):
        for i in range(across):
            x, y = left + (right - left) * i // across, top + (bottom - top) * j // down
            part = [value for line in tone[y:max(y + 1, top + (bottom - top) * (j + 1) // down)] for value in line[x:max(x + 1, left + (right - left) * (i + 1) // across)]]
            cells.append(sum(part) / len(part))
    if fit(cells, [float(cell) for line in STRIP for cell in line]) < STRIP_FIT:
        return box
    return box._replace(bottom=top - round(STRIP_GAP * (right - left)))


def flat(pixels: list[tuple[int, int, int]]) -> tuple[int, int, int] | None:
    middle = tuple(int(median(pixel[k] for pixel in pixels)) for k in range(3))
    near = sum(all(abs(pixel[k] - middle[k]) <= FLAT for k in range(3)) for pixel in pixels)
    return middle if near >= 0.97 * len(pixels) else None


def is_near(one: tuple[int, int, int] | None, other: tuple[int, int, int]) -> bool:
    return one is not None and all(abs(one[k] - other[k]) <= FLAT for k in range(3))


def without_margins(rows: Rows, box: Box) -> Box:
    left, top, right, bottom = map(int, box)

    def line(side: str, at: int, edges: list[int]) -> list[tuple[int, int, int]]:
        if side in ("left", "right"):
            return [tuple(rows[y][at * 3:at * 3 + 3]) for y in range(edges[1], edges[3])]
        return [tuple(rows[at][x * 3:x * 3 + 3]) for x in range(edges[0], edges[2])]

    edges = [left, top, right, bottom]
    for _ in range(2):
        for number, side in enumerate(("left", "top", "right", "bottom")):
            way = 1 if number < 2 else -1
            start = edges[number] if way == 1 else edges[number] - 1
            colour = flat(line(side, start, edges))
            if colour is None or not (min(colour) >= 225 or max(colour) <= 40):
                continue
            end = edges[(number + 2) % 4] if way == 1 else edges[(number + 2) % 4] - 1
            at = start
            while at != end and is_near(flat(line(side, at, edges)), colour):
                at += way
            within = at + way * 2
            if at == end or not 0 <= within < (len(rows[0]) // 3 if number % 2 == 0 else len(rows)):
                continue
            new = line(side, within, edges)
            if sum(max(abs(pixel[k] - colour[k]) for k in range(3)) > FLAT for pixel in new) >= SOLID * len(new):
                edges[number] = at + way if way == 1 else at
    return Box(*edges)


def middle_picture(rows: Rows, box: Box) -> Box | None:
    left, top, right, bottom = map(int, box)
    is_dark = right - left > WIDE * (bottom - top) and max(rows[top + 1][(left + 1) * 3:(left + 1) * 3 + 3]) < 40
    marks = [[max(rows[y][x * 3:x * 3 + 3]) > 40 if is_dark else min(rows[y][x * 3:x * 3 + 3]) < 225 for x in range(left, right)] for y in range(top, bottom)]
    down = [y for y, line in enumerate(marks) if sum(line) > 0.02 * len(line)]
    across = [x for x in range(right - left) if sum(line[x] for line in marks) > 0.02 * len(marks)]
    if not down or not across:
        return None
    found = Box(left + across[0], top + down[0], left + across[-1] + 1, top + down[-1] + 1)
    wide, high = found.right - found.left, found.bottom - found.top
    if wide < 40 or high < 40 or wide * high < LEAST_SHARE * (right - left) * (bottom - top) or wide * high > 0.94 * (right - left) * (bottom - top):
        return None
    inset = max(2, round(wide * 0.012))
    sides = (
        [marks[y - top][found.left + inset - left] for y in range(found.top, found.bottom)], [marks[y - top][found.right - 1 - inset - left] for y in range(found.top, found.bottom)],
        [marks[found.top + inset - top][x - left] for x in range(found.left, found.right)], [marks[found.bottom - 1 - inset - top][x - left] for x in range(found.left, found.right)],
    )
    return found if all(sum(side) >= SOLID * len(side) for side in sides) else None


def part(rows: Rows, box: Box) -> tuple[int, int, Rows]:
    left, top, right, bottom = map(int, box)
    return right - left, bottom - top, [row[left * 3:right * 3] for row in rows[top:bottom]]


def is_text(page: dict[str, float]) -> bool:
    return page["white"] >= TEXT_WHITE and page["text_rows"] >= TEXT_ROWS


def front(rows: Rows, box: Box, usual_shape: float) -> Box | None:
    wide = min((box.right - box.left) / 2, usual_shape * (box.bottom - box.top))
    right, left = box._replace(left=box.right - wide), box._replace(right=box.left + wide)
    here, there = seen(*part(rows, right)), seen(*part(rows, left))
    chosen, page = (left, there) if here["top"] >= EMPTY > there["top"] else (right, here)
    return None if is_text(page) else chosen


def frame(width: int, height: int, rows: Rows, usual_shape: float | None) -> Box | None:
    box = without_margins(rows, without_strip(rows, Box(0, 0, width, height)))
    box = middle_picture(rows, box) or box
    if usual_shape and usual_shape < 1 and (box.right - box.left) / (box.bottom - box.top) > max(WIDE, 1.45 * usual_shape):
        half = front(rows, box, usual_shape)
        if half is None:
            return None
        box = without_margins(rows, Box(*map(round, half)))
    return Box(box.left / width, box.top / height, box.right / width, box.bottom / height)


def has_cover_shape(width: float, height: float) -> bool:
    return SHAPES[0] <= width / height <= SHAPES[1]
