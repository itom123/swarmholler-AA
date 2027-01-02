# A desk for agents

An agent such as Claude can use the library of a member as a desk: it searches the books, reads the pages, and lays its answer on the shelf. The answer is a question with books. Each book has a reason and a line, and a tap opens the book at that line.

Nothing of this is on before a member connects an agent.

## For a member

1. On the profile page, go to **Agents** and press **Connect**.
2. Select the app. Press **Copy command** and run it in a terminal. For Claude Desktop, put the settings in its file.
3. The field glows while the library waits. When the agent asks for the first time, the dialog says that it is connected.

Then ask the agent about your books. If you ask for the books, it lays them on the page **Reading**. The newest answer is open when you see it for the first time. After that, each answer is one row with its covers. A tap opens it. The library keeps the last 30 answers.

A book from outside has the sign "Scry" and **Add**.

The switch **Deep Index** lets the agent look beyond the library. It is off at first. It uses [the daily budget](DEEP_INDEX.md) of the member, about one cent for each question.

To take the access away, select **Remove** in the menu of the agent. Its key stops at once.

## What an agent can do

| Tool | What it gives |
| --- | --- |
| `find_books` | The books of the member and the public ones, by title or author |
| `find_lines` | The lines on all pages that have the words. Up to six wordings in one call; a star stands for each ending. If no page has all the words, the closest pages come, with a note. A name gets no such pages, because a part of a name is a different person. `depth` tells how many books treat each wording. |
| `search_catalogues` | Books and papers outside the library, by the words of their titles. Each one says if it is here, and if it can come into the library. It is free. |
| `read_pages` | The text of up to six pages |
| `names` | The names of the [X-ray](XRAY.md), and nothing that comes after the place where the member reads. The agent can ask for the whole book only if the member wants that. |
| `marks` | The lines that the member marked with a highlighter |
| `look_beyond` | Who else has or quotes a line, and if a book exists. This tool is there only if the member switched on the Deep Index for this agent. |
| `lay_on_the_shelf` | Puts an answer on the page Reading |

Each answer of a tool names the book, the page and an address that opens the book there.

A PDF has two numbers for a page. `page` is its place in the file. `printed_page` is the number that stands on the page, and the one for a citation. The library finds it from the text: if half of the 21 pages around it have a number at the head or the foot with the same distance to their place in the file, this distance is right. If not, there is no `printed_page`. In a sample of 400 PDFs, 295 of the 352 books with 40 pages or more had one.

## How deep a topic is

A page that names a topic once is not an answer about the topic. So `find_lines` also counts, for each wording, the books that have it on ten or more pages. Two words must stand near each other: at most eight words apart. If fewer than four books have the first wording in this way, the answer has the sign `thin`, and the agent tells the member that the library is thin here. Then it searches the catalogues.

In the library of 2 January 2027, 629 books treat "Freud", 27 "mirror stage", 7 "Hito Steyerl", 3 "Korean art" and none "Ayoung Kim". The count needs 0.01 to 0.2 seconds. It stops after 0.3 seconds: a topic that needs longer is not thin.

## The search of all catalogues

For a topic that the library does not have, an agent uses `search_catalogues`. It asks the catalogues that the library keeps on its own computer, and [Copies](MANYCOPIES.md) if it is on. An agent gives up to six wordings of one question, also in different languages. The search puts the copies of one work together, and the works that fit best come first. A search needs one to four seconds.

Each work has one of these states. None of them comes from a catalogue entry alone:

| State | The test | Time |
| --- | --- | --- |
| `here` | The member can open it now. The library knows it by its file, by its ISBN, or by title, author, volume and language. | – |
| `on_the_way` | The member asked for it, and it is coming. | – |
| `ready` | Copies has it, or the list of files of a release names one clear file, and the release has 5 or more seeds. | seconds or minutes |
| `uncertain` | The file is clear, but the release has 1 to 4 seeds, or the file is part of a large package. | can take hours |
| `not_available` | There is no way to it, no seeds or no clear file. Or the library cannot open it, or it is too large for the vault. The answer gives the reason and the DOI. | – |

If the counts of seeds are older than 21 days, they count as 60 percent. So 5 old seeds are not enough for `ready`.

If fewer than five works fit and can come, and the member switched on the Deep Index for this agent, the library also asks the Deep Index one time.

An agent sees no file sum, no address and no name of a release. It gets a `work` id. The library keeps the work behind this id for 14 days, for this member only. A private book of a different member is never named: for the agent this book is not here.

The ranking looks at the words of the title and the author, at whole phrases, at the number of copies, and at the language and the years that were asked for. The first wording counts more. Solutions, summaries and workbooks go down. `babel/questions.json` has thirty questions to measure a change of this ranking.

## The rules

- **A line must stand in its book.** The library looks for each line of an answer in the book before it takes the answer. If one line does not stand there, it refuses the whole answer and tells the agent which one. A book from outside needs a line that `look_beyond` gave.
- **An agent reads.** It can add an answer to the shelf and nothing else. It cannot change, add or delete a book, a mark or a setting.
- **Handwriting, notebooks and personal papers stay here.** An agent gets only books that are public, or that have an ISBN, a DOI or a publisher. A private thesis is a personal paper, although it names its university. The Deep Index has the same rule. Notes by hand have no words in these answers, also if the library can read them.
- **Only a line of a book leaves.** `look_beyond` sends a line to Scry only after the library found it in a book here. `search_catalogues` sends the wordings of the agent to Copies and the Deep Index, and no words of a book.
- **A day has an end.** An agent can ask 90 times in one minute. All agents of a member together can read 600,000 letters in one day, about one book of 300 pages.

## How it works

The address is `/api/v2/mcp`. It speaks the Model Context Protocol over HTTP, without a session: one `POST` is one question.

A key has the form `ba_` and 43 signs. The library shows it once, and keeps only its SHA-256. A member can have eight agents. A suspension and a new password by mail remove all agents of the member.

| File | What it does |
| --- | --- |
| `babel/desk.py` | The protocol, the tools, and the addresses for the page |
| `babel/desk_keys.py` | The keys and the limits |
| `babel/desk_books.py` | Which books an agent can see, their pages, names and marks, and the proof of a line |
| `babel/desk_answers.py` | The answers on the shelf |
| `babel/catalogues.py` | The search of all catalogues: what is here, what is on its way, and the works that are kept (table `found_works`) |
| `wide_search.py`, `book_names.py` | The search in the catalogue service: wordings, works, ranking and states. Its address `/wide` answers this computer only. |
| `babel/printed_numbers.py` | The number that stands on a page |
| `babel/frontend/src/views/reading/Answers.tsx` | The answers on the page Reading |
| `babel/frontend/src/views/member/agents.tsx` | The list of agents and the dialog |
| `babel/frontend/src/library/agent-desk.ts`, `desk.ts` | The command, the addresses of lines, and the talk with the server |

`/read/<book>?page=12&line=…` opens a book at a line. It is an address as each other: you can keep it in a note. `/read?answer=<id>` opens an answer.

To try the tools without an agent:

```bash
claude mcp add --scope user --transport http library https://<library>/api/v2/mcp --header "Authorization: Bearer <key>"
claude mcp list
```

Tests: `test_babel_desk.py`, `test_wide_search.py`, `test_page_logic.mjs`, and the part `own` of `tools/reader_check.py`.
