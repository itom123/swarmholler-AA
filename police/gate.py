from __future__ import annotations

import json
import re
import shutil
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from typing import Any

from . import darkroom, eye, judge, ledger, patrol, workbench
from .leak import leaks

MOST_FILES, MOST_LINES = 8, 400
SOUND_PAGES, OTHER_PAGES, MOST_JUDGED = 24, 36, 6
SLOWER = 2.0


class Refused(RuntimeError):
    pass


def refuse(is_wrong: Any, why: str) -> None:
    if is_wrong:
        raise Refused(why)


def files(clone: Path, base: str) -> list[str]:
    names = workbench.changed(clone, base)
    refuse(not names, "Nothing changed.")
    refuse(outside := workbench.strangers(names), "These files must stay as they are: " + ", ".join(outside[:10]))
    refuse(any((clone / name).is_symlink() for name in names), "A link is not a file.")
    refuse(gone := [name for name in names if not (clone / name).is_file()], "These files are gone: " + ", ".join(gone[:10]))
    refuse(not any(name.startswith("babel/reader/") for name in names), "The reader itself did not change.")
    refuse(not any(name.endswith(".mjs") for name in names), "There is no test for the new rule.")
    refuse(len(names) > MOST_FILES, f"More than {MOST_FILES} files changed.")
    return names


def added(clone: Path, base: str, names: Sequence[str]) -> str:
    workbench.git(clone, "add", "--intent-to-add", "--", *names)
    lines = workbench.git(clone, "diff", "--unified=0", "--no-color", "--no-ext-diff", "--no-renames", base, "--", *names).splitlines()
    changed = [line for line in lines if line[:1] in "+-" and line[:3] not in ("+++", "---")]
    refuse(len(changed) > MOST_LINES, f"More than {MOST_LINES} lines changed. Make a smaller repair.")
    return "\n".join(line[1:] for line in changed if line[0] == "+")


def secrets(case: dict[str, Any]) -> list[str]:
    known = []
    for page in case["pages"]:
        said = ledger.read((ledger.folder_of(case) / page["shot"]).with_suffix(".json"), {})
        known += ["text: " + str(line.get("text") or "") for line in said.get("source", {}).get("blocks", []) + said.get("source", {}).get("lines", [])]
    with closing(patrol.library()) as library:
        for page in case["pages"]:
            for title, authors, name in library.execute("SELECT i.title, COALESCE(i.authors, ''), f.original_filename FROM items i JOIN item_files f ON f.item_id=i.id WHERE f.sha256=?", (page["sha256"],)):
                known += [f"title: {title}", f"filename: {name}"]
                known += [f"author: {one}" for one in re.findall(r"[^\W\d_]{2,}(?:[ .'-]+[^\W\d_]{2,})+", authors)]
    return known


def tests(clone: Path, base: str, names: Sequence[str]) -> None:
    changed = [name for name in names if name.endswith(".mjs")]
    is_good, said = workbench.run_tests(clone)
    refuse(not is_good, "Tests fail:\n" + said)
    with workbench.tree_at(clone, base) as mixed:
        is_proof = not workbench.run_tests(mixed, [workbench.brought(clone, mixed, name) for name in changed])[0]
        refuse(not is_proof, "The new test also passes with the old reader, so it proves nothing.")
        workbench.git(mixed, "checkout", "--quiet", "--force", "--detach", base)
        workbench.git(mixed, "clean", "-fdq")
        for name in names:
            if name.startswith("babel/reader/"):
                workbench.brought(clone, mixed, name)
        old = [name for name in changed if (mixed / name).is_file()]
        is_good, said = workbench.run_tests(mixed, old) if old else (True, "")
        refuse(not is_good, "Tests that were there before fail with the new reader:\n" + said)


def shown(folder: Path, at: int) -> dict[str, Any]:
    return ledger.read(folder / f"{at}.json", {})


def looked(folder: Path, at_pages: Sequence[int], pages: Sequence[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    looks = dict(zip(at_pages, eye.look_all([folder / f"{at}.jpg" for at in at_pages], [pages[at]["layout"] for at in at_pages])))
    if None in looks.values():
        raise eye.Away("the eye did not answer")
    return looks


def is_same(one: dict[str, Any], other: dict[str, Any]) -> bool:
    return bool(one) and json.dumps(one, sort_keys=True) == json.dumps(other, sort_keys=True)


def others(case: dict[str, Any], seed: str) -> list[dict[str, Any]]:
    mine = {ledger.key_of(page) for page in case["pages"]}
    book = [one for one in reversed(ledger.casebook()) if not one["broken"] and ledger.key_of(one) not in mine]
    healed = [one for one in book if one["by"] == "healed"][:SOUND_PAGES // 2]
    known = healed + [one for one in book if one not in healed][:SOUND_PAGES - len(healed)]
    watched = patrol.is_watched({one["item"] for one in known})
    return [ledger.page_of(one) for one in known if one["item"] in watched] + patrol.sample(OTHER_PAGES, seed)


def no_book_worse(clone: Path, base_tree: Path, case: dict[str, Any], folder: Path) -> int:
    pages = others(case, case["id"])
    old, new = folder / "base", folder / "new"
    before = ledger.read(old / "made.json", [])
    if len(before) != len(pages):
        shutil.rmtree(old, ignore_errors=True)
        before = darkroom.develop_many(base_tree, pages, old)
        ledger.write(old / "made.json", before)
    shutil.rmtree(new, ignore_errors=True)
    after = darkroom.develop_many(clone, pages, new)
    seen = [at for at, one in enumerate(before) if one["numbers"]]
    refuse(len(seen) < len(pages) // 2, "The darkroom could not open the pages.")
    refuse(lost := [at for at in seen if not after[at]["numbers"]], f"{len(lost)} pages of other books do not open any more: {after[lost[0]]['errors'][:2] if lost else ''}")
    refuse(sum(after[at]["seconds"] for at in seen) > SLOWER * sum(before[at]["seconds"] for at in seen) + 60, "The reader became slow.")
    moved = [at for at in seen if not is_same(shown(old, at), shown(new, at))]
    looks = looked(new, moved, pages)
    doubted = [at for at, look in looks.items() if look["broken"] or worse_numbers(before[at]["numbers"], after[at]["numbers"])]
    was = looked(old, doubted, pages)
    fresh = [at for at in doubted if not (was[at]["broken"] and was[at]["harm"] >= looks[at]["harm"])]
    refuse(len(fresh) > MOST_JUDGED, f"{len(fresh)} pages of other books look worse than before.")
    for at in fresh:
        if (verdict := judge.confirm(new / f"{at}.jpg", pages[at]["layout"], case["id"]))["broken"] and not judge.confirm(old / f"{at}.jpg", pages[at]["layout"], case["id"])["broken"]:
            raise Refused(f"A page of another book is damaged now and was sound before ({verdict['fault']}): {verdict['why']}")
    return len(moved)


def worse_numbers(old: dict[str, float], new: dict[str, float]) -> bool:
    return any(new[name] > old[name] for name in ("touching", "giant", "outside", "lost")) or new["left"] > old["left"] + 0.1


def healed(clone: Path, case: dict[str, Any], folder: Path) -> list[int]:
    made = darkroom.develop_many(clone, case["pages"], folder / "case")
    seen = [at for at, one in enumerate(made) if one["numbers"]]
    refuse(not seen, "No page of the case opens: " + "; ".join(str(one["errors"][:1]) for one in made)[:600])
    good, words = [], []
    for at in seen:
        verdict = judge.confirm(folder / "case" / f"{at}.jpg", case["pages"][at]["layout"], case["id"])
        if verdict["broken"]:
            words.append(f"Page {at}: still broken ({verdict['fault']}): {verdict['why']}")
        else:
            good.append(at)
    refuse(not good, "\n".join(words))
    return good


def check(clone: Path, base_tree: Path, base: str, case: dict[str, Any], folder: Path) -> dict[str, Any]:
    names = files(clone, base)
    new = added(clone, base, names)
    refuse(found := leaks(new, secrets(case)), "The change has words or names of a book in it: " + ", ".join(found))
    tests(clone, base, names)
    good = healed(clone, case, folder)
    return {"healed": good, "files": names, "moved": no_book_worse(clone, base_tree, case, folder)}
