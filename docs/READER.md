# The reader

One click on **Read** opens a PDF, an EPUB or a text file inside The Library of Babel. The tab **Reading** shows the books that the member opened. The engine is [Folio](https://github.com/proclus381/folio). The library adds the one click, the account and its own look.

The browser does the work: it draws the pages and sets EPUB and text files as books. The server sends files and keeps one small record for each book.

## Licence of the engine

**Folio has no licence.** On 25 December 2026 its author had not answered the request in [issue 5](https://github.com/proclus381/folio/issues/5). Thus:

- Folio's files are not in this repository. Do not add them, and do not add extracts or patches of them.
- `babel/reader/` contains only files that we wrote. `test_babel_reading.py` fails if another file is there.
- The server downloads one fixed version and gives it to signed-in members only.
- `BABEL_READER=0` in `babel/.env` switches the reader off. **Read** then opens a PDF in a new tab, as before.

If the author gives a licence, write it here and in [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).

## Parts

| Part | Task |
| --- | --- |
| `babel/reader_engine.py` | Downloads Folio at one commit into `babel/data/reader/`, compares it with a checksum, builds the reader page, and serves the files at `/reader/<version>/` |
| `babel/reading_shelf.py` | The record of each book for each member: `GET`, `PUT` and `DELETE /api/v2/reading/<item>` |
| `babel/reader/` | Our modules inside the reader page |
| `babel/frontend/src/library/reader.ts`, `ui/Reader.tsx` | The controller and the view in the library page |

| `tools/reader_upstream.py`, `tools/issues.py` | Bring [newer versions of Folio](#newer-versions-of-folio) |
| `tools/reader_check.py`, `tools/reader_check.mjs` | The CI check: read made-up books in Chrome |

| Module in `babel/reader/` | Task |
| --- | --- |
| `realm.js` | One storage for each account. No service worker. The reader rests while it is not on the screen. |
| `source.js`, `pdf.js` | A large PDF is read in pieces of 256 KB, so it opens before the full file is there. |
| `store.js`, `files.js` | Stand between Folio and its database |
| `place.js` | Decides when a book is sent to the account and taken from it |
| `account.js`, `ledger.js`, `merge.js` | Talk to the account, keep what it had last, and join two versions of a book |
| `books.js` | Brings a book, dresses it and opens it |
| `frame.js` | Shows the [print, not the paper](#on-a-phone) on an upright phone |
| `graphics.js` | Compiles the graphics programs before the first drawing |
| `parts.js` | The list of controls that a member may see |
| `boot.js`, `skin.css` | Start and look |

Folio's own files do not change. An import map replaces two of its modules, `js/store.js` and `vendor/pdfjs/pdf.min.mjs`, with ours. Ours load the original with `?engine` at the end of the address.

## How a book opens

1. The pointer on **Read** starts the reader in a hidden frame.
2. The click shows the cover at once. It flies from its place on the page to the middle.
3. A PDF of more than 6 MB opens from its first pieces. The rest follows while the member reads, and no piece comes twice. Other files arrive in full first, and the page asks for them while the reader starts. The browser sets an EPUB or a text as a book.
4. The title, the author and the cloth colour come from the library, not from the file.
5. The book opens at the last place, without the shelf behind it.

The second time, the book is already in the browser and opens at once.

## What is kept where

| What | Browser | Account |
| --- | --- | --- |
| The file, the pages that were set, small pictures | Yes | No |
| Place, bookmarks, typesetting, binding, shelves | Yes | Yes |
| Highlights and handwriting | Yes | Yes, up to 6 MB for each book |
| Light, wall and tools | Yes | No |

- The databases have the account number in their name, for example `folio-library@7`. A second account in the same browser has its own shelf.
- **Signing out removes the books from the browser.** This occurs only if the account has everything. The reader compares each book and its notes with the account first. If something is missing there, the books stay until the next sign-in.
- The record goes to the account 20 seconds after a page turn, 4 seconds after a note, and when the member leaves the book.
- The record shows which books a member reads. The pages do not show it to an administrator, but the database contains it.

## One file, one place

A file can be in the library several times: for example, a public book and the member's own copy of it. For the member it is one book. Thus the record belongs to the file (its SHA-256) and not to the item. The table `reading_shelf` has the key member, file and form.

- **The reading name** is the id under which the reader of a member knows a file (table `reading_names`). It is written once: with the first record, or when an own copy is stored while a public item with this file is there. Then it is the id of the public item. The page gets it as [`readsAs`](../babel/README.md#one-file-one-entry).
- **Thus nothing has to move.** The own copy, the public book, a copy in the trash and a restored one have the same place and notes. This is also correct for a device that was away and comes back with notes that it did not send.
- **An address leads to a file.** `/api/v2/reading/<name>`, `/api/v2/items/<name>/download` and `/pages` take the reading name, or the id of an item that the member has or could see before. If the member can no longer see that item, they use another item with the same file that the member can see. If there is none, the answer is `no_item`.
- **Nobody learns of a private item.** Two members with the same file have two names and two records. The id of an item that was never public leads other members to nothing.
- **Deleted for good:** the records of a member go with the last item that has the file: an own one (also in the trash), a public one, or the one that gave the name. The database does this itself (trigger `reading_goes_with_the_last_item`), so each way to delete an item cleans up.
- **An item gets another file** (the Reading Room sync): its records stay with the item. If the member has another item with the old file, the records stay with that file, and the file gets a new reading name. The same is true if an item goes away and returns with another file. A name must never lead to another file.
- **Limit:** if the member already reads the new file as another item, the records of the old file stay with the old file. They come back with that file.

Before the vault, each item had its own record. The first start with the new tables moves the records to the files (`move_to_files`). If a member has two records of one file, they become one: the notes and bookmarks of both, and the place that was read last. If the two do not fit together, because the book was set with other pages or a record is damaged, the later one counts. Then the old table stays in the database as `reading_shelf_of_items`, so that nothing is thrown away.

`test_babel_reading.py` checks these rules.

## Two devices

Each browser keeps the record that the account had last (`ledger.js`). It compares its own book with that record, and also the record that it gets. Thus it knows which side changed something:

- **Only one side changed it:** that change stays. This applies to the place, each bookmark, the shelf, the binding and each page of notes.
- **Both sides changed it:** the later change stays. Bookmarks of both stay. If both wrote on the same page, the page gets the notes of both.
- **To open a book is not to read it.** The place has its own time (`placeAt`). The first three pages of a book that is new in a browser do not count, because the place of the account can come later than the book.
- **Another type:** pages have other numbers after a change of type. A closed book is then typeset again at its next opening. An open book, or one with notes that were not sent, is typeset at once with the type of the account, and its notes move with their words.
- **Removed books:** a book that was removed on one device leaves the other, unless it is open there or was read there later. A removal without a connection is repeated.
- **The account went back** (a restored backup): each browser sends its books again.

Each record has a revision. The server refuses a record that does not follow the revision it has (409), and sends its own record with the answer. Each request names its account, so a tab of another member cannot write.

A book leaves the browser without a removal only if the server says `no_item`. A 404 of an older server, or an empty answer, removes nothing.

`test_reader_sync.mjs` simulates three devices with lost connections and closed tabs. At the end, all of them must have the same book, and no note may be missing. To try other random stories: `SEEDS=1000-2000 node --test test_reader_sync.mjs`.

## Our look comes first

Folio's interface is not our interface. These rules hold for each version:

- **Styles.** `skin.css` stands in the first layer of the page, and the server adds `!important` to each of its lines. A rule of Folio cannot win, not even with `!important`. The skin states each value that belongs to our look, also if Folio has the same value today.
- **Controls.** `parts.js` lists the controls that we show. A control or a window that is not on the list stays hidden. Its line or section goes with it.
- **Behaviour.** One click opens a book, and Back leads to the page before. Titles, authors and cloth colours come from the library. Import, backup and the catalogue of other libraries are switched off.

**To show a new control of Folio:** add its selector to `parts.js`, give it our look in `skin.css`, and look at it on a computer and a phone, light and dark. [UI.md](UI.md) has the design rules.

## On a phone

An upright phone shows one page at a time. Folio fits the paper on the screen, and the margins leave letters of about 9 pixels. `frame.js` fits the print instead: about 12 to 13 pixels, and the full page is still on the screen. Nothing is typeset again, so page numbers and notes stay the same on all devices.

- **One frame for the book.** The frame comes from the positions of the words on 20 pages, evenly over the book. Left and right pages have mirrored frames. Thus the view does not move from page to page. The browser keeps the frame, so the next opening knows it at once.
- **Print is never cut.** A page with a wider table or picture shows all of it. The next page has the usual view again. Page numbers, running heads and footnotes are print.
- **The paper is one step away.** Pinch out a little to see the whole paper with the notes in its margins, and further for both pages. Two taps go back to the print.
- **A scan without words shows the paper.** So do wide screens, and tablets, whose letters are large enough.

## The first drawing

On Windows, a browser that has not seen Folio before needs some seconds to compile its graphics programs. The page cannot answer during that time if Folio draws too early. Thus `graphics.js` runs the first pass as "compile, do not draw" and waits in the background. `realm.js` holds Folio's frames until then.

The floor and the wall behind the shelf use one program that Windows compiles again at its first use (1.4 seconds). A book that opens from the library does not show them, so it does not wait for them.

## Security

- The files come from one commit. The checksum covers all of them. A file that does not match is not installed.
- The content policy of the reader lets it talk to the library only. It cannot send a book to another server. Folio's catalogue of other libraries is thus switched off.
- Members only: without a session, `/reader/` answers 401.
- An EPUB becomes typeset pages. Its scripts do not run.

## Newer versions of Folio

The [fixing agent](AUTO_SYNC.md#pull-requests-that-repair-themselves) brings them. Nobody has to do anything.

1. It looks at Folio four times a day. A version must have rested for a day, because Folio often corrects a version within hours. If Folio changes each day for a week, the newest version that is one day old comes.
2. It downloads the version and compares each file with the commit.
3. It compares the code with the version in use, and refuses code that wants more than a reader needs: the page around the reader, cookies, the library's own addresses, other connections, text that runs as code. A bundled library must be an official release (npm). Other licence terms also stop a version.
4. It opens a pull request that changes `COMMIT` and `CONTENT` in `babel/reader_engine.py`, and nothing else. The text lists what is new in Folio and which new controls stay hidden.
5. CI reads three made-up books in Chrome with the new version. One click must open them, the place and a highlight must reach the account and a second browser, and our look must stand.
6. If CI passes, the pull request merges and [goes live](GOING_LIVE.md). The files are on the server before that, so members do not wait. The version before stays there for 14 days.

| If | Then |
| --- | --- |
| CI fails | The fixing agent repairs our files, up to three times. It can read both versions of Folio in its clone. |
| The repair does not help | The pull request is closed. The reader stays on its version until Folio has a newer one. |
| A version is refused | The reader stays on its version. An issue with the label `needs-owner` gives the reason. |
| Nothing came for 30 days although Folio is newer | One notice |

**Rules for a repair:**

- Change our files only. Never copy a file or a part of Folio into the repository.
- Keep our look and our way to use the reader. Do not remove a line of `skin.css`, a control of `parts.js` or a check to make a version pass. If Folio gave a control another name, use the new name.
- If Folio changed what our modules use (`folio.reader`, `folio.shelf`, `folio.ui`, the exports of `js/store.js` and `js/leaves.js`), change our module.

**By hand:** `python tools/issues.py engine` takes the newest version now, without the waiting time. After an agent read the reason and found it harmless, `python tools/issues.py engine --accept <commit>` takes a refused version. To stop a version, convert its pull request to a draft. While the draft is open, no other version comes.

The version is in the address, so browsers take the new files at once. An open tab can finish with the old page if the commit is the same. After a new commit, it must load the page again.

**Limit of the check.** It finds code that asks for too much in plain words. It cannot find code that hides this with care. The reader runs on the address of the library, so such code could act as the member who reads. The day of waiting and the refusal of unreadable code make this less probable. A separate address for the reader would exclude it.

## Limits

- MOBI, AZW3, FB2 and DjVu files have no **Read** button.
- The reader needs WebGL 2 and import maps (Chrome, Edge and Firefox of 2023 or later, Safari 16.4 or later). Other browsers keep the old behaviour.
- If a newer Folio sets texts in another way, marks in a text that was set by the old version can be in the wrong place on a second device.
- Two tabs of one browser with the same book are two devices for the account.
