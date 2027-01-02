from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from typing import NamedTuple

import doors

BIG = "A-ZÀ-ÖØ-ÞĀĆČĎĐĒĘĚĞĪİŁŃŇŌŐŘŚŞŠŤŪŮŹŻŽ"
FAR_EAST = "\u3400-\u9fff\uac00-\ud7af"
SMALL = r"(?:(?:de|du|des|la|le|van|von|der|den|di|da|del|della|dos|ten|ter|el|al|bin|ibn) ){0,3}"
WORD = rf"[{BIG}][\w'’\-]{{1,30}}"
FAMILY = rf"{SMALL}{WORD}(?: {WORD})?"
GIVEN = rf"(?:[{BIG}]\.[ \-]?|[{BIG}][\w'’]{{0,20}}[ \-]?){{1,4}}"
OTHERS = r"(?:,? (?:and|und|et|y|e|&) [^.()“”\"]{3,60}|,? et al\.?)?"
EDITS = r"(?:,? \(?[Ee]ds?\.?\)?)?"
PLACE = rf"(?:St\.? )?{WORD}(?:(?: and | & | |/|-){WORD}){{0,4}}(?:, (?:[A-Z]{{2}}|[A-Z][a-z]{{2,5}}\.|{WORD})(?:,? and {WORD}(?: {WORD})?)?)?"
YEAR = r"(?P<year>1[5-9]\d\d|20\d\d)(?!\d)"
TITLE = rf"(?P<title>[{BIG}¿¡\d][^“”\"()]{{3,180}}?)"
HELPED = r"(?:(?:Trans|Edited|Ed|Eds|Translated|With|Introduction|Foreword|Übersetzt|Hrsg|Traduit|\d+(?:st|nd|rd|th)? [Ee]d|Vol|Rev|Second|Third)[^“”\"]{2,140}?\. )?"
DASHES = r"(?:[—–―_]{2,}|-{3,}|[—―])"
NOTE = re.compile(rf"(?<![\w’'])(?P<name>(?:[{BIG}][\w'’\-]{{0,24}}(?:\. ?| )){{1,3}}{SMALL}{WORD}){OTHERS}{EDITS}, {TITLE},? \((?:[^():]{{0,60}}: )?(?P<house>[^():]{{2,60}}), {YEAR}[a-z]?\)")
LISTED = re.compile(rf"(?<![\w’'])(?:(?P<name>{FAMILY}, {GIVEN}?){OTHERS}{EDITS}|(?P<again>{DASHES}))(?:(?<=\. )|\.? )(?![{BIG}]\.){TITLE}\. {HELPED}{PLACE}: (?P<house>[^:“”\"()]{{2,60}}?), {YEAR}")
DATED = re.compile(rf"(?<![\w’'])(?:(?P<name>{FAMILY}, {GIVEN}?){OTHERS}{EDITS}|(?P<again>{DASHES}))[.,]? ?\(?{YEAR}[a-z]?\)?[.,:]? {TITLE}(?:\. |, |\? |! | \([^()]{{2,60}}\)[.,] ){HELPED}(?P<house>{PLACE}: [^:“”\"()]{{2,60}}?)[.,;]")
MARKED = re.compile(rf"(?P<name>[{FAR_EAST}]{{2,4}}(?:[·・][{FAR_EAST}]{{1,8}})?)(?: ?(?:지음|저|엮음|편|著|编|編))?[,，：:、 ]{{1,2}}[『《](?P<title>[^』》『《]{{2,60}})[』》](?:[^『《\d]{{0,40}}{YEAR})?")
ENTRY = re.compile(rf"(?<![\w’'])({FAMILY}, {GIVEN}?)(?:{OTHERS}{EDITS})[.,]? (?=[“‘\"(\d{BIG}])")
REST = re.compile(r"[,.;:]?\s+(?:trans(?:lated|\.| by)?|ed(?:ited|s?\.| by)|vol(?:ume|s?\.)|rev(?:ised|\.)|\d+(?:st|nd|rd|th) ed(?:n|ition|\.)|second edition|third edition|with an? (?:introduction|foreword)|übers\.|hrsg\.|trad\.)\b.*$", re.I)
SEASON = re.compile(r"(?:spring|summer|autumn|fall|winter|january|february|march|april|may|june|july|august|september|october|november|december|no\.|vol\.|issue)\b", re.I)
WRONG = re.compile(r"^(?:ibid|op\. cit|see |cf\.|in |press|university|chapter|figure|plate|table|untitled)|https?:|www\.|\bpp?\. ?\d", re.I)
SEE = re.compile(r"^(?:see(?: also)?|cf\.?|also|in|and|but|for|from|voir|siehe|vgl\.?) ", re.I)
WORDY = re.compile(r"[^\W\d_]{3}|[\u3400-\u9fff\uac00-\ud7af]{2}")
NAMED = re.compile(rf"[{BIG}][\w’'\-]+|[{FAR_EAST}]{{2,4}}")
FORMS = (NOTE, LISTED, DATED, MARKED)
MOST_WORKS, MOST_WORDS = 1500, 24


class Cited(NamedTuple):
    author: str
    title: str
    year: int
    pages: int

    @property
    def work(self) -> doors.Work:
        return doors.Work((self.title,), (self.author,), "", "")


def short(title: str) -> str:
    return doors.squeeze(doors.TAIL.sub("", title)) or doors.squeeze(title)


def key_of(author: str, title: str) -> tuple[str, str]:
    return doors.family_of(author), short(title)


def writer_before(text: str, at: int) -> str:
    found = None
    for found in ENTRY.finditer(text, max(0, at - 1500), at):
        pass
    return found[1] if found else ""


def title_in(said: str) -> str:
    title = REST.sub("", " ".join(said.split())).strip(" ,.;:–—-")
    return "" if WRONG.search(title) or not WORDY.search(title) or len(title.split()) > MOST_WORDS else title


def cited_on(text: str) -> Iterable[tuple[str, str, int]]:
    for form in FORMS:
        for found in form.finditer(text):
            said = found.groupdict()
            if SEASON.match(said.get("house") or ""):
                continue
            author = SEE.sub("", said.get("name") or writer_before(text, found.start())).strip(" ,.-")
            title = title_in(said["title"])
            if title and doors.family_of(author):
                yield author, title, int(said["year"] or 0)


def cited(parts: list[str]) -> list[Cited]:
    found: dict[tuple[str, str], tuple[str, str, int]] = {}
    for part in parts:
        for author, title, year in cited_on(part) if "19" in part or "20" in part or "18" in part or "《" in part or "『" in part else ():
            key = key_of(author, title)
            known = found.get(key)
            found[key] = (author if not known or len(author) > len(known[0]) else known[0], title if not known or len(title) > len(known[1]) else known[1], year or (known[2] if known else 0))
            if len(found) >= MOST_WORKS:
                break
    named = Counter(name for part in parts for name in {doors.fold(one) for one in NAMED.findall(part)}) if found else Counter()
    return [Cited(author, title, year, named[family]) for (family, _), (author, title, year) in found.items()]
