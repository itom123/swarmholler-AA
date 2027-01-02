# A desk for agents

An agent such as Claude can use the library of a member as a desk: it searches the books, reads the pages, and lays its answer on the shelf. The answer is a question with books. Each book has a reason and a line, and a tap opens the book at that line.

Nothing of this is on before a member connects an agent.

## For a member

1. On the profile page, go to **Agents** and press **Connect**.
2. Select the app.
   - **Claude** is Claude in the browser, on the desktop and on a phone. Open the link to its connectors, select **Add custom connector**, and give it the address. Select **API key**, and paste the key. Claude then keeps the connector for the account, so that it works on each device. On a team plan, only an owner can add a connector, and all members of the team would then use this one key: do not do this.
   - For **Claude Code**, press **Copy command** and run it in a terminal.
   - **Other** gives the address and the key for a different app.
3. The field glows while the library waits. When the agent asks for the first time, the dialog says that it is connected.

Then ask the agent about your books. If you ask for the books, it lays them on the page **Reading**. The newest answer is open when you see it for the first time. After that, each answer is one row with its covers. A tap opens it. The library keeps the last 30 answers.

A book from outside has the sign "Scry" and **Add**. A web page that the library cannot keep stands there with the name of its site and an arrow. It opens in a new tab.

Books that are not here but can come stand in a row of pale covers below the answer. A press on a cover adds the book to the vault:

| Cover | Meaning | A press |
| --- | --- | --- |
| Pale, with a plus | The book can come | adds it |
| Pale, with an empty ring, "Waiting" | It waits its turn | opens a menu with **Cancel** |
| Pale, with a ring that turns, "Connecting" | The library looks for a source that sends it | opens a menu with **Cancel** |
| With a ring that fills, "6 min left" | It loads. The ring shows how much is here, and the cover gets its colour with it | opens a menu with **Cancel** |
| With a full ring, "Adding" | The file is here. The vault checks it | opens a menu with **Cancel** |
| Pale, with a circular arrow and the reason | It did not come | tries again |
| Full colour | It is here | opens the book |

The switch **Add to vault** lets the agent do this itself, up to 20 books a day. The agent can then also keep web pages for you: a page of a museum or an article of a magazine becomes a private article in your vault, and you can read and mark it like a book. It is off at first. Without it, the agent can only lay the covers there, and the member decides.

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
| `lay_on_the_shelf` | Puts an answer on the page Reading: books with a line, and after them works that can come |
| `send_to_vault` | Adds up to ten works to the vault of the member. This tool is there only if the member switched on **Add to vault** for this agent. |
| `on_the_way` | What became of these works: on the way, here, or why one did not come, and if the agent can read it now. It needs the same switch. |
| `keep_page` | Keeps the text of a public web page as a private article of the member. It needs the same switch. |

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

## How a book comes

A work often has several copies in different places. An order goes through them in this order, and takes the first good one that arrives:

1. [Copies](MANYCOPIES.md): one file, in seconds.
2. Source Z, if it has the book and at least three downloads of the day are left. It sends a file in seconds. If it is busy, the order waits up to ten minutes for it. If the member asked for more than three books at a time, it goes after the releases, because then nobody waits for one of them.
3. A release with sufficient seeds. A PDF or an EPUB in the language of the work goes before all others, and a copy with a year goes before one without. Then the copy that loads least comes first: a small book in a block of 256 MB costs 256 MB, and few seeds make each megabyte slower.
4. Copies and papers that are less certain, then a part of a large package up to 1 GB.

The library tries at most three copies, and the live search of Source Z only if a book with the same title, author, volume and language is there. At Source Z, a copy with a year and a publisher goes first.

- **A good copy is better than a quick one.** On 2 January 2027 the library brought a *Grundrisse* that somebody had printed from a website: small, quick and poor. Since then, it looks into each book that an order brings (`babel/home_made.py`). A book is home-made if an address of a website and a date stand on its pages, if it is office paper without an imprint, if Calibre or a similar program made it on office paper, or if an EPUB has no imprint at all. Then the library tries the next copy, and at Source Z one more. If nothing better arrives, the first one comes back without a second download. Scans without words, files of InDesign and papers are not judged, and a file that a member chose stays.
- **What the rule finds.** In the 2,874 PDF books of the library, it found 228: websites in print, files of a word processor and conversions, but also 47 parts of one official report. A wrong verdict costs one more try, and no book. In the catalogue, 19 of 100 home-made copies have no year, and only 2 of 100 of the others.
- **A copy that sends nothing gives its place to the next one.** A release has its files in blocks, and a block counts only when it is complete. The block is often 256 MB, also for a small book. So the library waits one minute, and one more second for each quarter of a megabyte of the block: about 18 minutes for 256 MB. In the trial, such books needed 5 to 10 minutes.
- **A slow copy gives its place too.** If a release still needs more than ten minutes after its first minute and a half, and a different release has the book, the library tries that one. If no other copy is better, the slow one comes back and stays. A release that stood still for a minute and a half gives its place at once, also shortly before its end.
- **The quickest order goes first.** Each member has a turn, and in a turn the order that loads least starts. A large one does not hold the small ones.
- **A companion is not the book.** A workbook, a study guide, a book of solutions or a documentary collection often has the title of the book itself. It is a work of its own, and it never arrives in the place of the book.
- **The last copy gets more time** if no other book waits. If one waits, it steps aside and has one more turn after six hours. After three days, the order ends.
- **A day has 20 books** for each member, counted over all their agents and their own presses on the covers. Three books at a time use the releases, and the next one starts when a place is free. Source Z and Copies have places of their own. Nothing starts if the disk has less than 50 GB free.
- **The library learns.** It notes what each release did (table `way_results`). If a release failed two times in 30 days with no success after that, its books are `uncertain`. After three times, they are not offered. If fewer than 95 of 100 books that were `ready` arrive, the number of seeds for `ready` goes up by itself: 5, 8, 12, then 20.
- **The file decides.** The file must have the sum of its catalogue entry. Then it goes the same way as each book that a member adds: [the vault](VAULT.md) checks it, reads its details and makes its text searchable. The book is private or public by the same rules as before.

A book that an order brought is readable for the agents of this member, also if the file names no publisher and no ISBN.

## Web pages

Catalogues have little on living artists, recent shows and news. An agent that can search the web finds the pages. `keep_page` makes them a part of the library, so that each quoted line has the same proof as a line of a book.

1. The agent gives the address. The library loads the page itself, [through the worker abroad](SECURITY.md), and never takes the text from the agent.
2. The library reads `robots.txt` of the site first, also after a redirect, under the name `SwarmhollerLibrary`. If the site does not allow the page, or its `robots.txt` does not answer, nothing is loaded.
3. It keeps the main text with its headings, without menus, forms and pictures. Title, authors, site, date and language come from the details that the page gives. A PDF is kept as it is.
4. The article has its address and the day on its first page, and the link **Website** on its own page in the library. It is in the index immediately.

A page has at most 5 MB, a load has 15 seconds, and a day has 20 pages for each member. The same address is kept once. A page for paying readers, or one without text for a program, is not kept. Then the agent gets the reason and a `link`, and it can lay this link on the shelf.

**A kept page is always private.** The member has no switch to make it public, the server refuses it, and a rule in the database stops each other way.

In the trial of 2 January 2027, the library kept six of six pages of museums about Ayoung Kim in 4 to 6 seconds each. An agent then answered from them with the line, the page and the address of each source.

## The rules

- **A line must stand in its book.** The library looks for each line of an answer in the book before it takes the answer. If one line does not stand there, it refuses the whole answer and tells the agent which one. A book from outside needs a line that `look_beyond` gave.
- **An agent reads.** It can add an answer to the shelf. With the switch **Add to vault**, it can also add works that the library itself found with `search_catalogues`. It can also name a public web page, but the library loads this page itself. It cannot give a file. It cannot change or delete a book, a mark or a setting.
- **Handwriting, notebooks and personal papers stay here.** An agent gets only books that are public, or that have an ISBN, a DOI or a publisher. A private thesis is a personal paper, although it names its university. The Deep Index has the same rule. Notes by hand have no words in these answers, also if the library can read them.
- **Only a line of a book leaves.** `look_beyond` sends a line to Scry only after the library found it in a book here. `search_catalogues` sends the wordings of the agent to Copies and the Deep Index, and no words of a book.
- **A day has an end.** An agent can ask 90 times in one minute. All agents of a member together can read 600,000 letters in one day, about one book of 300 pages.

## The library suggests by itself

Once a week, the page Reading can have an answer that no agent gave. The library looks for it alone, while [nobody uses it](TRAFFIC.md), and only in its own catalogues: nothing leaves this computer. There are two kinds, and they take turns:

- **Cited in the books you read.** The library reads the bibliographies and the footnotes of the books that the member read or marked. A work that two or more of these books cite comes first. Then come works of authors that one of the books names on eight pages or more, in turns from book to book and at most two of one author. Only works that the library does not have, and that can come now, are there. The reason under the pointer names the books that cite the work.
- **More on a topic.** The library remembers for 90 days what the agents of a member searched in the catalogues, and which works they saw. It asks again. If the topic is still thin in the library, and two or more new works can come now, they are there. If the library has become deep enough, it forgets the topic.

A suggestion has two to six pale covers. Nothing comes without a press. The same work is suggested once.

**The library learns how often.** The next suggestion waits until the member saw the last one. Each week there is at most one. If a member adds nothing from three in a row, the time doubles, and then again with each one, up to 16 weeks. A suggestion that the member removes counts as two. One added book brings the weekly rhythm back. A member who was not here for 30 days gets none.

In a try with the real shelves on 2 January 2027, the 21 books that one member had read gave four works that two of them cite, and all four could come. The reader of bibliographies needs 0.1 to 1.4 seconds for a book.

## The monthly measure

Once a month, in the quiet time, the library measures itself with the thirty questions of `babel/questions.json`. **Admin → Overview** shows the result in the panel **Growth**:

| Number | What it is |
| --- | --- |
| Orders that arrived | Of the orders that ended in the last 60 days, without the cancelled ones |
| Promises kept | Of the releases that were `ready` by their seeds and were tried in the last 60 days. Below 95 of 100, [the limit goes up](#how-a-book-comes) |
| Time to arrive | The middle time from the order to the book on the shelf |
| Search | The middle time of one search of all catalogues |
| Books | The public books that treat the topic on ten or more pages, and how many more than one month before. The bar is full at 20 books |
| Can come | The works for the topic that the library does not have and that can come now, from the first 20 |

The thinnest topics come first. They are the best place for the next books. On 2 January 2027, four topics had no book: Korean art of the 1980s, Ayoung Kim, monochrome painting in Korea, and contemporary art in Southeast Asia. For each of them, three to six good works could come. The deepest were the dreams in Freud (61) and biennials (59).

The topics are fixed, and come from no member. In `questions.json`, `topic` has the words that count books, and `words` the wordings of the search.

Tests of both: `test_babel_growth.py`, `test_babel_citations.py`, `test_babel_measure.py`.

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
| `babel/orders.py` | The orders: the copies of a work in their order, the follower that tries one after the other, and the limits (tables `orders` and `way_results`) |
| `babel/web_pages.py` | The kept web pages: the text of a page, its details, and the article |
| `web_page.py` | The load in the catalogue service: address, `robots.txt`, limits. Its address `/page` answers this computer only. |
| `wide_search.py`, `book_names.py` | The search in the catalogue service: wordings, works, ranking and states. Its address `/wide` answers this computer only. |
| `babel/growth.py`, `babel/growth_lane.py` | The suggestions: gaps, footnotes, and their rhythm (tables `topics` and `suggestions`). `BABEL_GROWTH=0` stops them. |
| `babel/measure.py` | The monthly measure (table `measures`) and its numbers for the admin page |
| `babel/citations.py` | The works that a book cites, from the usual forms of bibliographies and footnotes in Latin letters, Chinese and Korean. It reads books, not articles. |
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

Tests: `test_babel_desk.py`, `test_babel_orders.py`, `test_babel_web_pages.py`, `test_web_page.py`, `test_wide_search.py`, `test_page_logic.mjs`, and the part `own` of `tools/reader_check.py`.
