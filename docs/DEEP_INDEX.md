# The Deep Index

The Deep Index is the Scry catalogue (`D6`), a snapshot of February 2026. It has books that the local indexes do not have. Each search costs the operator about one cent of Scry credit.

## For a member

The Index icon in the source bar has three states. A press goes to the next one.

| State | Search |
|---|---|
| On | The local indexes, as usual. |
| Glowing | The local indexes and the Deep Index. New finds come first, in the same section. |
| Off | The other sources only. |

- If Index is the only source that is on, it does not go off.
- A glow that starts after a search waits 0.8 seconds, then it searches again. A quick press through to "off" costs nothing.
- The browser remembers the state.
- The account panel of the profile page shows what is left of the budget for today.
- A guide with pictures explains this once, on the first visit to the search page. `guides_seen` keeps who saw it.

Each new find has the sign **Scry** as its last tag, and the link "Data via Scry" in its menu. The terms of Scry ask for a credit with a link that everyone can see. Do not remove the sign.

The order of the new finds: the title that was asked for, then the other titles that agree. Under an ISBN, the usual title comes first. Solutions, answers, summaries and study guides come after their book, unless the search asks for them. `companions()` in `federation.py` decides this: the title must have such a word, hold the whole title of a different find, and name the same author.

If the Deep Index refuses or is silent, the usual results stay and a short message tells why. If the budget is used up, the glow also goes out.

### A remembered sentence

While Index glows, the search also finds a book by words from its pages.

- Words in quotation marks are a line at once.
- Six words or more without quotation marks are first a title. If no title has them, they are a line.
- One word of the line can be wrong.
- Each card shows the line as it stands in the book. The work with the most copies comes first: this is usually the source, and the others quote it.
- A book that is in the vault opens at the line.

### Beyond the open book

The loupe in "Find in this book" has the same glow. The first press of the loupe over selected words finds them in the open book, as before. A press on the loupe in the field looks further, and another press comes back. To go there at once, hold the loupe over the selected words.

- First comes the passage in a published translation, and in the original if the open book is a translation. Then come the books and papers that quote the line.
- Each find shows the words that agree. A find without them does not show.
- A find is **Read** if it is in the vault, and opens at the line. If not, the plus adds it to the vault.
- A line that was asked before comes back at once and costs nothing, until the book closes.
- The loupe stays plain if the Deep Index is off, and for a private paper: a private item without an ISBN, a DOI and a publisher.

### The published translation

If a book is translated in the reader and the library does not have a published translation of it, the settings of the translation show an empty cover with the glowing loupe. A press looks for the published translation and [corrects the names](TRANSLATION.md#names-as-published) as it prints them, for about one cent. The plus on its cover adds it to the vault. A book that was asked once is not asked again. The row is not there if no published translation is known, if the Deep Index is off, or for a private paper.

### A book that recognises itself

"Edit details" has a loupe in the field of the title. It finds the details of a book in two steps.

1. **Plain loupe: the editions.** It asks Open Library, the Library of Congress and Crossref for the editions of this title and author. Year, publisher and ISBN have a yellow mark if the file prints them. The edition with the most marks comes first. A press on an edition fills the fields, a second press gives the old details back. Nothing is saved before "Save".
2. **Glowing loupe: the words of the file.** It is there at once if the title is empty, and after the first step if the title is known. The library takes two sentences from pages far apart and looks for the book that has both. It looks in the vault first, which costs nothing, and then in the Deep Index (about one cent). If two pages do not decide, a third one does. The panel shows the work and the two sentences with their pages, then its editions.

- **Two pages must agree.** A sentence that stands in a different book can be a quotation. The same title and author on two pages far apart is no accident.
- A sentence must be whole, with 11 to 30 words, without numbers, and each of its longer words must stand on other pages of the library too. This leaves out misreadings of a scan.
- The publisher and the year count as printed only on the title pages and the imprint page. The ISBN counts on the first 14 and the last 6 pages.
- For an article, the same press gives the journal, the volume, the pages and the DOI. For an excerpt, it gives the name of the book.
- The glow needs the Deep Index. Without it, the loupe stays plain and asks the vault only.

Tried on 1 January 2027 with eight books and one article that are in the library. Seven books in two languages and the article came back with the right title and author, for 0.2 to 1.4 cents and in 2 to 7 seconds. One of them, a part of a novel, needed its third sentence. A book of poems was not found.

## For the librarian

**Sources → Deep Index** shows the Scry credit that is left, the cost and the searches of today, and the members who used it. Two settings: a switch for all members, and the budget for each member a day. The budget is 1 dollar at first. It starts again at midnight, in the time zone of the library computer.

The budgets of all members together can be more than the credit. Scry sells the credit: add to it there.

## How it works

| File | Role |
|---|---|
| `scry_lookup.py` | The only file that talks to Scry. It reads the cost of each answer. |
| `federation.py` `deeper()` | Asks for file records, removes what the local indexes have, and keeps only records that can be downloaded. |
| `webapp.py` `POST /archive` | One search. The header `X-Deep-Index-Cost` tells the cost in billionths of a dollar. The same question costs nothing for one day. `GET /catalogs` lists `archive` only if there is a key. `GET /api/admin/deep-index` reads the credit. |
| `scry_lines.py` | Finds who has a line (`quotes`) and how an edition says it (`editions`). It asks for a few rare words of the line and proves each answer against the whole line. |
| `webapp.py` `POST /archive/quotes`, `/archive/editions` | The same two questions over HTTP, with the same cost header and the same memory of one day. |
| `babel/beyond.py` | `POST /api/v2/beyond` for members: takes the budget, refuses private papers, and asks the language model for the titles of the other editions. |
| `babel/recognise.py` | `POST /api/v2/recognise`: picks the sentences, compares the answers, and finds which edition the file prints. |
| `babel/frontend/src/views/member/recogniser.tsx` | The loupe and the panel in "Edit details". |
| `babel/reader/beyond.js`, `excerpt.js` | The glow in the reader and the finds under it. |
| `babel/frontend/src/library/beyond.ts` | Tells the reader which finds are in the vault, and adds the others. |
| `babel/deep_index.py` | The budget. It reserves 4 cents before a search and writes the true cost after it, so that searches at the same time cannot pass the limit by much. |
| `babel/server.py` | `POST /archive` for members, `/api/v2/admin/deep-index`, `/api/v2/me/deep-index/taught`. |
| `babel/frontend/src/library/live-adapter.ts` | Joins the two lists into pages. |
| `babel/frontend/src/ui/SourceOrb.tsx`, `rail.css` | The glow. |
| `babel/frontend/src/ui/DeepGuide.tsx`, `babel/guide/` | The guide and its pictures. |

What a line costs: who quotes it, 0.2 to 1.5 cents; the other editions, 0.3 to 1.5 cents. Each question has its own limit at Scry, so that a line of very common words cannot cost more.

Rules for a question to Scry, measured on 1 January 2027:

- Each question needs a `LIMIT` in numbers, also with `GROUP BY`.
- `hasAllTokens(lower(text), [...])` on `books.passages` costs about a tenth of the same words joined with `AND`. More words make it cheaper.
- Chinese and Japanese lines go with `LIKE '%piece%'`: it uses an index of three signs.
- `academic.papers` needs rare words, in the letters of the line.
- A reply is cut at `max_chars`. Without a higher limit, long passages come back in parts.
- A refusal costs the whole limit of its question.

Babel keeps no search words of the Deep Index: only the member, the time, the cost, the number of results and the duration, for 90 days.

The direct page has the same icon. It has no members, so it has no budget and no guide.

## The pictures of the guide

They are real pictures of the search page and the account panel with a made-up library. There are four steps, each for a wide and a narrow screen, light and dark. Take them again if the source bar or the account panel changes. They must show made-up books and a made-up member only.
