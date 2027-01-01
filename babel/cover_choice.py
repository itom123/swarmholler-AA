from __future__ import annotations

from statistics import median

SMALL = (12, 18)
LIKE = 0.8
FLAT = 20.0
NEAR = 25.0
LEAST_EDGE = 300
GOOD_EDGE = 450
SHAPES = (0.5, 1.2)
GROUND, BARE = 32, 0.85
WHITE = 248
PADDED = 0.9
OPEN_EDGE = 0.5
PAPER, GREY, INK, MOST_INK = 225, 26, 150, 0.06
COPY = "archive"
SHOP = "shop"
STORE = "weread"


def likeness(one: list[int], two: list[int]) -> float:
    middle, other = sum(one) / len(one), sum(two) / len(two)
    spread, wide = sum((value - middle) ** 2 for value in one) ** 0.5, sum((value - other) ** 2 for value in two) ** 0.5
    if spread < FLAT or wide < FLAT:
        return float(spread < FLAT and wide < FLAT and abs(middle - other) < NEAR)
    return sum((value - middle) * (value_two - other) for value, value_two in zip(one, two)) / (spread * wide)


def ground(small: list[int]) -> tuple[float, ...]:
    return tuple(median(small[part::3]) for part in range(3))


def is_same_cover(one: list[int], two: list[int]) -> bool:
    if is_bare(one) and is_bare(two) and max(abs(a - b) for a, b in zip(ground(one), ground(two))) > NEAR:
        return False
    return likeness(one, two) >= LIKE


def is_bare(small: list[int]) -> bool:
    paper = ground(small)
    dots = [small[at:at + 3] for at in range(0, len(small), 3)]
    return sum(max(abs(value - middle) for value, middle in zip(dot, paper)) <= GROUND for dot in dots) >= BARE * len(dots)


def has_bars(picture: dict) -> bool:
    if picture["width"] < PADDED * picture["height"]:
        return False
    small, (wide, high) = picture["small"], SMALL
    column = [min(small[3 * (down * wide + across) + part] for down in range(high) for part in range(3)) for across in range(wide)]
    return column[0] >= WHITE and column[-1] >= WHITE and min(column) < WHITE - GROUND


def is_of_goods(picture: dict) -> bool:
    if picture["width"] < PADDED * picture["height"]:
        return False
    small, (wide, high) = picture["small"], SMALL
    edge = [min(small[3 * at:3 * at + 3]) for at in range(wide * high) if at % wide in (0, wide - 1) or at // wide in (0, high - 1)]
    return sum(light >= WHITE for light in edge) >= OPEN_EDGE * len(edge)


def is_title_page(picture: dict) -> bool:
    dots = [picture["small"][at:at + 3] for at in range(0, len(picture["small"]), 3)]
    is_plain = min(ground(picture["small"])) >= PAPER and max(max(dot) - min(dot) for dot in dots) <= GREY
    return picture["source"] != SHOP and is_plain and sum(max(dot) < INK for dot in dots) <= MOST_INK * len(dots)


def groups(pictures: list[dict]) -> list[list[dict]]:
    found: list[list[dict]] = []
    for picture in pictures:
        same = [group for group in found if any(is_same_cover(picture["small"], one["small"]) for one in group)]
        found = [group for group in found if not any(group is one for one in same)] + [[picture, *(one for group in same for one in group)]]
    return found


def best(group: list[dict]) -> dict:
    return max(group, key=lambda one: (one["source"] != COPY and one["height"] >= GOOD_EDGE, one["height"]))


def is_agreed(group: list[dict]) -> bool:
    return len({one["source"] == SHOP for one in group}) > 1


def choose(pictures: list[dict]) -> dict:
    usable = [one for one in pictures if max(one["width"], one["height"]) >= LEAST_EDGE and SHAPES[0] <= one["width"] / one["height"] <= SHAPES[1]]
    if not usable:
        return {"none": "no picture is large enough"}
    if stored := [one for one in usable if one["source"] == STORE]:
        whole = [one for one in stored if not is_of_goods(one)]
        return {"sure": best(whole)["name"]} if whole else {"none": "the picture is a photo of the goods"}
    rich = [one for one in usable if not is_bare(one["small"]) and not is_title_page(one) and not has_bars(one)]
    alike = groups(rich or usable)
    sure = [group for group in alike if is_agreed(group)]
    if len(sure) > 1:
        return {"none": "this edition has two covers"}
    if sure:
        if {one["isbn"] for one in rich or usable} - {one["isbn"] for one in sure[0]}:
            return {"none": "the printed numbers have different covers"}
        return {"sure": best(sure[0])["name"]}
    if not rich:
        return {"none": "the only pictures are pages of text or plain cloth"}
    if len(alike) == 1:
        return {"alone": best(alike[0])["name"]}
    return {"none": "the sources do not agree"}
