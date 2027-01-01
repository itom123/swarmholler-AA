# The page police

The reader prints a translation into the lines of a page. No rule knows every book, so some pages are damaged: lines on other lines, type that is too large, old print between the new words. The page police finds such pages and repairs the reader. It runs by itself on the PC of the library, because it needs the real books. It has nothing to do with the worker for GitHub issues (`tools/issues.py`).

## One round

`tools/page_police.py work` runs every ten minutes. Each step is small, and only one round runs at a time.

| Step | What it does | Who decides |
|---|---|---|
| `follow` | Looks if a pull request is merged and live. Then it looks at the pages of the case again. It does the same with old cases after each change of the reader, there without the judge: these pages are known to be damaged. | eye and judge |
| `look` | Opens pages in the real reader, out of sight (`police/darkroom.py`), and shows the pictures to the eye. First the pages that somebody read, then books that nobody looked at for the longest time. | eye |
| `confirm` | Shows the pictures that the eye calls damaged to the judge. The judge does not know what the eye said. | judge |
| `mend` | Repairs one case (below). | gate |
| `learn` | Once a week: tries to improve the instructions (below). | exam |
| `tell` | Shows one notice a week if cases need help. | |

The **eye** is the small model of the library (`police/eye.md`). The **judge**, the **repair agent** and the **coach** are always Claude Opus 5.6 (`police/claude.py` is the only door to it).

## A repair

A case has up to twelve pages with the same fault. The agent gets a fresh copy of `main`, the pictures, and the lines and blocks that the reader found (`police/playbook.md`). It has no shell. It has a workbench (`police/workbench.py`) with two tools: run the tests of the reader, and photograph a page of the case with its change.

Then the gate decides (`police/gate.py`). It is fixed code, and the agent cannot change it:

1. Only files of the reader, its tests and `docs/TRANSLATION.md` changed. There are no words, titles or names of a book in the change.
2. All tests pass. The tests that were there before pass with the new reader. The new test fails with the old reader.
3. A new judge sees no damage on at least one page of the case.
4. Up to sixty pages of other books are photographed with the old and with the new reader. If one is damaged now and was sound before, the repair is refused.

The agent hears why the gate refused, and has one more try. A repair that passes becomes a pull request. From there it takes the same way as each other change: CI, merge, live. Its text has only fixed sentences and counts.

If a repair passed but could not be sent, it is kept. The next round checks it again and sends it, without a new agent.

After two tries a case is `stuck` and waits for a person or a session of Claude.

## It improves itself

The design follows the work on recursive self-improvement. Three gains are kept apart, and `status` shows each one with its proof:

- **Task gain:** pages that are right now and were damaged before.
- **Retained gain:** a better text for the eye or for the repair agent, that did better on pages it had not seen.
- **Improver gain:** a better text for the coach itself, that leads to more gains than the text before.

Each judged page goes into the casebook. One half of the books is the school, the other half is the exam. The coach sees only the school. A new text for the eye stays only if it makes fewer faults on the exam and misses no more damaged pages. A new playbook stays only if a case that was stuck passes the gate with it. If a text does worse in real work, the one before comes back by itself. Each version is kept.

The gate, the judge, the limits and this list are not in reach of the coach.

## Limits

| What | Limit |
|---|---|
| Eye | $0.30 a day |
| Pages without a reader | 240 a day, none while enough cases wait |
| Judge | 30 doubts a day |
| Repairs | 3 a day, 2 tries a case, $8 a try |
| Judge, repairs and coach together | $60 a month |
| Time on the PC | low priority, eight logical processors |

## Privacy

- Public books and the books of the owner are watched. Nothing is kept about the private books of other members: no picture, no number.
- A report from a reader has the book, the page, the language, the form of the screen and seven numbers. It never says who read the page. A member can send 300 pages and 40 pictures a day.
- Pictures, cases and notes stay on the PC, outside the repository (`swarmholler-agent-work/police`).
- `BABEL_POLICE=off` stops the reports of the readers.

## Commands

```powershell
python tools/page_police.py status
python tools/page_police.py show <case>
python tools/page_police.py report <item> <page> <language> --shape phone
python tools/page_police.py stop
python tools/page_police.py start
python tools/page_police.py back playbook
```

`report` puts a page that somebody saw into the cases. `ops/windows/install-police.ps1` installs the task, `-Remove` takes it away.

## For a session of Claude that works on the reader

Look at `status` first. A case that is `stuck` has its history, its pictures and the last words of the agent in the folders that `show` names. A repair by hand goes through a pull request as usual; the police sees by itself that the pages are right, and closes the case.
