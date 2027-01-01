from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

import catalogue
import imprint

PUBLISHED, SCAN, PRIVATE_PAPER, UNSURE = "published", "scan", "private", "unsure"
SMALL_WORDS = frozenset("a an and at by de der des die du et for from in la le les of on or the to und with 1 2 3 i ii iii".split())
THESIS = re.compile(
    r"(?i)\bin partial fulfil+ment\b|\b(?:thesis|dissertation|essay|report) (?:is )?(?:submitted|presented) (?:in|for|to|as)\b|\bsubmitted (?:in|for|to|as)\b[^.]{0,80}\b(?:degree|requirements)\b|"
    r"\bdeclare that (?:this|the) (?:thesis|dissertation|work)\b|\b(?:doctor of philosophy|master of (?:arts|philosophy|science|fine arts|research))\b|博士学位论文|硕士学位论文|學位論文|学位論文|硕士论文|碩士論文|博士論文"
)
DEGREE = r"(?:degree|requirements?|award|doctorate|ph ?d|master of|doctor of)"
HANDED_IN = re.compile(
    rf"\b(?:submitted|presented|submission)\b(?: \S+){{0,30}}? (?:for|of|in) (?:the |a )?(?:\S+ )?{DEGREE}\b|\b(?:thesis|dissertation)\b(?: \S+){{0,6}}? (?:submitted|presented) (?:to|at|by)\b|\bpartial fulfil+ment\b|\bin candidacy for\b|"
    r"\b(?:umi number|umi dissertation|proquest llc|dissertation publishing)\b|\binaugural ?dissertation\b|\bzur erlangung\b|\bpour (?:obtenir|l obtention)(?: \S+){0,6} (?:grade|doctorat|docteur|diplôme)\b|\bter verkrijging van\b|\bpara (?:optar|obtener)(?: \S+){0,6} (?:grado|título|doctor)\b"
)
NAMES_ITSELF = re.compile(
    r"\b(?:doctoral|ph ?d|d ?phil|m ?phil|master s?|masters) (?:thesis|dissertation)\b|\bth[èe]se de doctorat\b|\btesis doctoral\b|\btesi di (?:laurea|dottorato)\b|\b(?:proefschrift|diplomarbeit|magisterarbeit|masterarbeit|doktorarbeit|doktorsavhandling|doktoravhandling)\b"
)
SAID_TO_BE = re.compile(r"(?i)(?:an? )?(?:\w+ (?:university|college) )?(?:doctoral|ph\.?\s?d\.?|d\.?phil\.?|m\.?phil\.?|master['’]?s) (?:thesis|dissertation)\b")
CHINESE_THESIS = re.compile(r"(?=.*(?:[博硕碩]士(?:学位|學位)?|学位|學位)\s?[论論]\s?文)(?=.*(?:指导教师|指導教授|指导老师|导师|研究生|学号|學號|申请|申請|学科|答辩|授予))")
MARK_OF_THESIS = "thesis_file"
LONGEST_TITLE_PAGE, LONGEST_COVER, AT_THE_TOP, TITLE_PAGES = 1500, 300, 12, 8
STUDY = re.compile(
    r"(?i)\b(?:(?:doctoral|ph\.?\s?d\.?|master'?s|m\.?phil|undergraduate) (?:thesis|dissertation)|module (?:handbook|outline|programme|leader|code)|course(?:work)? (?:handbook|guidelines|outline)|learning outcomes|marking criteria|submission deadline|"
    r"candidate (?:handbook|number)|student (?:number|id)|assessment brief|seminar programme|research proposal|curriculum vitae)\b"
)
GUIDE = re.compile(
    r"(?i)\b(?:reading list|further reading and resources|toolkit|code of (?:human research )?ethics|professional resource|research guide|library guide|referencing|citation style|style guide|user (?:manual|guide)|instructions? (?:sheet|for use)|worksheet|questionnaire|inventory of items|"
    r"book of abstracts|conference programme|programme of events|exhibition (?:guide|handout)|press release|calendar|planner|transcript|handout|abstract submission|call for papers|catalogue of (?:items|products)|product (?:data|description))\b"
)
PRIVATE = re.compile(
    r"(?i)\b(?:strictly private|private and confidential|invoice (?:number|no|date)|sort code|account number|iban|national insurance|passport (?:no|number)|tenancy agreement|payslip|boarding pass|booking reference|medical record|nhs number|date of birth|visa application|bank statement|"
    r"order (?:number|confirmation)|receipt|dear (?:sir|madam)|yours (?:sincerely|faithfully)|kind regards|best wishes,)\b"
)
FORMS = re.compile(r"(?i)\b(?:worksheet|questionnaire|please (?:tick|circle|indicate)|instruction sheet|user manual|quick start|all rights reserved\.? downloaded for your use only|style guide|referencing guide|print(?:ed)? from (?:the )?web)\b")
WEB = re.compile(r"(?im)^\s*(?:https?://|www\.)\S+(?:\s+\d+/\d+)?\s*$|\b\d{1,2}/\d{1,2}/\d{2,4},? \d{1,2}[:.]\d{2}\b.{0,120}|\bPage \d+ of \d+\b.{0,60}https?://")
SERIAL = re.compile(r"(?i)\bissn\b[:\s]*\d{4}-?\d{3}[\dx]|\bvol(?:ume|\.)?\s*\d+[^\n]{0,30}\b(?:no|issue|number|iss)\b\.?\s*\d+|\b\d+\s*\(\d{1,2}(?:[-–/]\d{1,2})?\)\s*[:,]?\s*(?:pp?\.\s*)?\d+\s*[-–]\s*\d+|\bjstor\b|stable url|author\(s\):|\bto cite this article\b|published online|taylor (?:&|and) francis|sage publications|project muse|第\s*\d+\s*[卷期]")
DOI = re.compile(r"(?i)\b10\.\d{4,9}/[^\s\"<>]{3,}")
HOUSE = re.compile(r"(?i)\b(?:university press|(?:[A-Z][\w&'-]+ ){1,3}(?:press|books|publishers?|publishing|verlag|éditions|editions|editorial)|penguin|routledge|verso|bloomsbury|springer|palgrave|macmillan|blackwell|gallimard|suhrkamp|semiotext|zone books|minuit|einaudi)\b|出版社|出版社|書局|书局|書店")
NAMED = re.compile(r"(?i)z-?lib|libgen|anna.?s archive|97[89]\d{10}|\bisbn\b|university press|\bpublish(?:er|ing)|_\d{4}(?:\.pdf)?$|\(\d{4}")
PAPER = re.compile(r"(?i)\b(?:thesis|dissertation|redacted|proposal|bibliography|handbook|diary|notes?|letter to|artist statement|seminar|coursework|assignment|draft|minutes|agenda|application|receipt|invoice|ticket|menu)\b")


def is_title_page_of_thesis(page: str) -> bool:
    words = " ".join(re.findall(r"[^\W_]+", page.casefold()))
    named = NAMES_ITSELF.search(words)
    return len(words) <= LONGEST_TITLE_PAGE and bool(HANDED_IN.search(words)) or bool(named) and (named.start() <= AT_THE_TOP or len(words) <= LONGEST_COVER) or len(words) <= LONGEST_COVER and bool(CHINESE_THESIS.search(words))


def is_thesis(pages: list[str]) -> bool:
    return any(map(is_title_page_of_thesis, pages[:TITLE_PAGES]))


def calls_itself_a_thesis(*details: str | None) -> bool:
    return any(SAID_TO_BE.match(said or "") for said in details)


def is_known_thesis(item: Mapping[str, Any]) -> bool:
    return MARK_OF_THESIS in json.loads(item["extra"] or "{}") or calls_itself_a_thesis(item["subtitle"], item["description"])


def spoken(value: str) -> str:
    return f" {catalogue.folded(value.replace('_', ' '))} "


def names_of(authors: list[str]) -> set[tuple[str, str]]:
    parts = ([word for word in catalogue.folded(name).split() if len(word) > 1] for name in authors)
    return {(words[0], words[-1]) for words in parts if len(words) > 1}


def knows(name: str, authors: set[tuple[str, str]]) -> bool:
    said = spoken(name)
    return any(f" {first} " in said and f" {last} " in said for first, last in authors)


def points(name: str, pages: list[str], about: str, is_pdf: bool, count: int, size: int, authors: set[tuple[str, str]]) -> int:
    text, front = "\n".join(pages), "\n".join(pages[:3])
    said = f"{name}\n{front[:1500]}"
    has_isbn = bool(catalogue.printed_isbns(text) or catalogue.printed_isbns(about))
    is_serial = bool(SERIAL.search(front) or DOI.search(front))
    marks, is_known = max(map(imprint.score, pages), default=0), count >= 3 and knows(name, authors)
    found = 4 * has_isbn + (4 if marks >= 5 else 2 if marks >= 3 else 0) + (3 if is_serial else bool(SERIAL.search(text)))
    found += bool(HOUSE.search(text)) + bool(NAMED.search(name)) + 2 * is_known
    if is_pdf:
        found += 2 if count >= 150 else count >= 100
    else:
        found += 3 if size > 120_000 or "<dc:publisher" in about and size > 20_000 else 1
    if THESIS.search(front):
        found -= 8
    elif not has_isbn:
        is_paper = PAPER.search(name.replace("_", " ")) and not is_serial and marks < 5 and not is_known
        found -= 5 * bool(STUDY.search(said) or is_paper)
    if not has_isbn:
        found -= 8 * (len(PRIVATE.findall(text)) >= 2) + 4 * bool(GUIDE.search(said) and not is_serial) + (len(WEB.findall(text)) >= 3)
    return found


def judge(name: str, seen: dict, authors: set[tuple[str, str]]) -> str:
    pages = seen["front"]
    size = sum(map(str.isalnum, "".join(pages)))
    if seen["is_pdf"] and size < min(1500, 50 * max(1, len(pages))) and not catalogue.printed_isbns("\n".join(pages)):
        return SCAN
    found = points(name, pages, seen["about"], seen["is_pdf"], seen["pages"], seen["letters"], authors)
    return PUBLISHED if found >= 2 else PRIVATE_PAPER if found < 0 else UNSURE
