# X-ray in the reader

The X-ray shows who and what is in a [book](READER.md): people, places, groups, works, and the terms that the book gives its own meaning. It marks their names on the page. A tap on a name opens a card. It works in each PDF, EPUB and text that has words, for each member, and it always speaks the language of the page.

The idea and the rules for names come from the plugin [Dynamic X-ray](https://github.com/smartscripts-nl/dynamic-xray) for KOReader. There, a reader writes each entry by hand. Here, the library reads the book.

## What the member sees

- **One sign in the bar**, beside the sign of the [translation](TRANSLATION.md). A press shows the marks, and the next press takes them away. Each book remembers it.
- **It comes with the first translation.** When a member translates a book for the first time, its X-ray goes on too. A member who takes it off keeps it off: in that book, and in the next books that they translate. When they switch it on again, it comes again with new books.
- **A right-click on the sign, or a long press, opens its settings:** the list of all names, the kinds to mark, once a page or every time, the ink, and "Show what comes later".
- **The marks are printed on the page.** They are fine lines below the name, in the ink of the book. People, places and groups have a line, works a wave, and terms dots. They turn with the page and get sharp when the member zooms.
- **The card** has the name, one sentence, up to three things that the book said until now with their pages, a row of bars for the whole book, and the people and things it belongs to. A tap on a page number, on a bar or on an arrow goes there. A tap on another name opens its card, with a way back.
- **It never tells what comes later.** The card, the bars and the list end at the open page, and a name comes into the list on the page that mentions it first. "Show what comes later" opens the rest.

### With a translation

The card, the list and the marks use the names that stand in the translation, and the card has the name of the original below. When the member selects another language, changes the direction or shows the original, the X-ray changes with it. Nothing must be set.

### Names that lead to books

The card of a work has its book beside the name. The card of an author has the books of this author in a row. A tap on a cover opens the book. There are no words for this: the cover is the door.

| The cover | What it says | A tap |
| --- | --- | --- |
| Full | The book is in the library | Opens it |
| Pale, with a plus | The local indexes have an edition | Adds it to the vault. The jacket fills from below while the file comes, and the real cover takes its place |
| An empty shape with the glowing loupe | The local indexes have no edition | Asks the [Deep Index](DEEP_INDEX.md), from the budget of the member |
| None | No edition is known, or the book names no author | |

- **The book in the language of the page comes first**, then the one in the language of the original.
- **A book that is open is no door to itself.** Other editions of it neither.
- **The list of all names** has the same covers, small, at the end of a line.
- If an edition cannot come, the plus returns with the next edition.

`babel/doors.py` finds the books. A title must agree without its subtitle, its volume and its article, and the author must agree too: a title alone is never enough. A person is the author of a book only with the full name. Parts of a book, such as "Chapter 3", and titles that everybody uses, such as "Letters", are not looked for.

`babel/doors_lane.py` looks in the local indexes ahead of time, for each book that has an X-ray, so that a card has its cover at once. It keeps the answers in `babel/data/doors.sqlite3`, and asks for an edition that it did not find again after 30 days. `BABEL_DOORS=0` stops the lane. An answer of the Deep Index is not kept.

| API | Task |
| --- | --- |
| `POST /api/v2/doors` | The books of all names of a book. With `id` it looks for one name now, and with `far` it asks the Deep Index for it |

## One reading for both

`babel/xray.py` makes the index with the language model of the library. The index belongs to the file, not to the member, so a book is read once.

| Step | Result |
| --- | --- |
| **Read** | The text of the file in parts of about 11,000 letters, or 5,000 in Chinese and Japanese, six at a time. Each part gives two sentences about what happens, and up to 14 names |
| **Settle** | The names of all parts together. Two names of one person become one entry, and two sisters stay two. It also says what kind of book this is |
| **Sift** | The terms once more by themselves. What every reader knows, such as "ring" or "window", goes, also if the plot needs it |
| **Carry** | One good form of each name in the language of the translation, and a note for the translator: the tone, the tense, and how people address each other |
| **Echoes** | The words that return in the book, with one wording in the language of the translation. Only for a book that somebody translates. See [Echoes](TRANSLATION.md#echoes) |
| **More** | The sentences of one card in that language, when a member opens it |

- **The answers are checked.** A name must stand in the part, letter by letter. A name in a translation must have the letters of its language, or it is asked once more. A fact must bring words that stand there, and its place comes from them. Pronouns, plain words and made-up entries are dropped.
- **The first pages come first.** The marks start with the opening of the book and the pages around the member. The rest follows, and the settings show how far it is.
- **After a break it goes on.** If the model fails or the service restarts, the next request starts at the step that is missing. Parts that are already kept are not read again. While the book is open, the reader asks again by itself.
- **The translation uses the same index.** The names go into its glossary, and each question brings what happened just before and who is on the page. Thus a long book keeps its people, its pronouns and its tone. See [Where the words come from](TRANSLATION.md#where-the-words-come-from).

The index is in `babel/data/translations/<file>/xray.json`, and its names in a language in `<language>.xray.json`. They go when no book has the file any more.

| API | Task |
| --- | --- |
| `POST /api/v2/translation/xray` | The index of a book that the member can read, as far as it is there. It starts the reading |
| `POST /api/v2/translation/xray/more` | The sentences of up to 24 cards in the language of the book's direction |

The letters that it reads count for the [daily limit](TRANSLATION.md#where-the-words-come-from) of the member who starts it. A part that fails does not count. At the limit, all names that are read stay, and the rest follows when a member with letters left opens the book. The reading leaves a quarter of the limit for the pages (`FOR_THE_PAGES`), so that a very long book does not stop its own translation. At most four questions go to the model at the same time, so that a translation does not wait for a long book. The switch `BABEL_TRANSLATION=0` also switches off the X-ray. [SECURITY.md](SECURITY.md#translation-and-x-ray-in-the-library-of-babel) tells what leaves the computer.

## How a name is found on the page

| Module in `babel/reader/` | Task |
| --- | --- |
| `names.js` | Finds the names in a text, and selects which ones get a mark |
| `marking.js` | Knows where the letters of a name are, on the original and on the translation |
| `nameline.js` | Draws the lines, waves and dots into the picture of the page |
| `xray.js` | The sign, the state of each book, and the order of work |
| `namecard.js`, `namelist.js` | The card, and the settings with the list |
| `doors.js`, `pearl.js` | The covers in the card and in the list, and the glowing loupe |
| `signs.js`, `knobs.js`, `deeper.js` | What it shares with the translation and with the window "i" |

- **All forms of a name count:** "Ada Verrell", "Mrs. Verrell", "Verrell, Ada", and "Verrell" if nobody else has this name. If two people share a form, the one who was named last on the page wins.
- **Endings count too:** "Ada's", the plural of a term, and the cases of Russian, Polish, Czech, Greek, Finnish and others. In Korean a particle can follow. In Chinese and Japanese a name can break at the end of a line.
- **Accents, hyphens and quotation marks do not matter.**
- **The page stays calm.** Once a page means: only the first mention, and at most 14 names and 6 terms.
- Headings, page headers and contents pages get no marks.

## Newer versions of Dynamic X-ray

The [fixing agent](AUTO_SYNC.md#pull-requests-that-repair-themselves) does this four times a day. Nobody has to do anything.

1. It brings the fork [itom123/dynamic-xray](https://github.com/itom123/dynamic-xray) up to its parent, as the button **Sync fork** does.
2. It takes the newest version that has rested for a day, and compares 17 functions with `babel/dynamic_xray/pin.json`. They hold the rules for names: variants, short names, family names, plurals and strong matches. Comments and spaces do not count.
3. If they are the same, nothing else happens.
4. If one changed, it files an issue with the difference. The fixing agent decides whether the rule also helps here, changes `names.js`, adds a test, and takes the new pin. It merges when CI is green.

| If | Then |
| --- | --- |
| A function is gone, the licence is another one, or the text has hidden letters | The pin stays. An issue with the label `needs-owner` gives the reason |
| GitHub cannot sync the fork for a day | One notice. The X-ray still works |

**By hand:** `python tools/issues.py rules` does all steps now, for both forks. `python tools/xray_upstream.py` compares the fork with our pin, and `--take` writes the new pin.

**Rules for a repair:** Dynamic X-ray is Lua for KOReader, and nothing of it runs here. Never copy a file from it. Rewrite the rule in `names.js`, and prove it in `test_reader_names.mjs`.

## Tests

- `test_babel_xray.py`: the reading, the checks, the names in a language, the echoes, and the context for the translator, with a made-up model. `test_babel_translation.py`: who can ask for it, and when it goes on by itself. `test_xray_upstream.py` and `test_issues.py`: the fork.
- `test_reader_names.mjs`: names in Latin letters, Korean, Chinese, Japanese, Arabic and Russian, and the lines below them. `test_reader_fit.mjs` and `test_reader_flow.mjs`: the lines of a translation.
- `test_babel_doors.py`: which books belong to a name, who can see them, the lane, and the budget.
- `tools/reader_check.py --parts xray`: the marks, the card, its book, the settings, the list, two languages, an EPUB and a phone, in Chrome.

## Limits

- The index is as good as the text of the book. A bad scan gives fewer names.
- A book gets at most 180 names, the most important ones first.
- If the model gives no good form of a name twice, the name stays as the book prints it.
- A book without text gets no X-ray. The library looks again after six hours.
- The model can take two people for one, or the other way round. The card then has the facts of both.
- A name that the translation does not use in its settled form gets no mark there. The card still opens from the list.
