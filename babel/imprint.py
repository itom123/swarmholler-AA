from __future__ import annotations

import re

LONGEST = 6000
MOST_PAGES = 2
ENOUGH = 3
SIGNS = (
    (3, r"\bISBN\b|\be-?ISBN\b|\bISSN\b"),
    (3, r"cataloging[- ]in[- ]publication|cataloguing[- ]in[- ]publication|library of congress|british library catalogu|dépôt légal|deutsche nationalbibliothek|图书在版编目|圖書在版編目|CIP\s*数据"),
    (3, r"版权页|版權頁|版权所有|版權所有|出版发行|出版發行|奥付|発行所|発行者|발행처|펴낸곳"),
    (2, r"all rights reserved|tous droits réservés|alle rechte vorbehalten|todos los derechos|tutti i diritti|все права защищены"),
    (2, r"(?:©|\(c\)|copyright)\s*(?:by\s+)?[^\n]{0,60}\b1[5-9]\d\d\b|(?:©|\(c\)|copyright)[^\n]{0,60}\b20\d\d\b"),
    (2, r"\bfirst (?:published|edition|printing)\b|\bpublished (?:by|in)\b|\boriginally published\b|\berste auflage\b|\bpremière édition\b|第\s*[\d一二三四五六七八九十]+\s*版|第\s*[\d一二三四五六七八九十]+\s*刷"),
    (1, r"\bprinted (?:in|and bound)\b|\bprinted by\b|\bimprimé\b|\bgedruckt\b|印\s*刷|定\s*价|定\s*価"),
    (1, r"\bno part of this (?:book|publication)\b|\breproduced\b[^.]{0,80}\bpermission\b"),
)
_SIGNS = tuple((weight, re.compile(pattern, re.I)) for weight, pattern in SIGNS)


def score(page: str) -> int:
    return sum(weight for weight, sign in _SIGNS if sign.search(page))


def imprint(pages: list[str]) -> str:
    marked = [(score(page), -index) for index, page in enumerate(pages)]
    best = sorted((entry for entry in marked if entry[0] >= ENOUGH), reverse=True)[:MOST_PAGES]
    return "\n\n".join(pages[-index].strip()[:LONGEST] for _, index in sorted(best, key=lambda entry: -entry[1]))
