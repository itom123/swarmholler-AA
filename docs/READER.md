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

| Module in `babel/reader/` | Task |
| --- | --- |
| `realm.js` | One storage for each account. No service worker. The reader rests while it is not on the screen. |
| `source.js`, `pdf.js` | A large PDF is read in pieces of 256 KB, so it opens before the full file is there. |
| `store.js`, `files.js` | Stand between Folio and its database |
| `place.js` | Sends place, bookmarks and marks to the account, and takes them from it |
| `books.js` | Brings a book, dresses it and opens it |
| `graphics.js` | Compiles the graphics programs before the first drawing |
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
- **Signing out removes the books from the browser.** This occurs only if the account has everything. If not, the books stay until the next sign-in.
- The record goes to the account 20 seconds after a page turn, 4 seconds after a note, and when the member leaves the book.
- The record shows which books a member reads. The pages do not show it to an administrator, but the database contains it.

## Two devices

Each record has a revision. A device sends the revision that it knows. If the account has a newer one, the server answers 409 with that record, and the device joins the two:

- The later reading gives the place. Bookmarks of both stay.
- Marks are joined page by page. For the same page, the device that sends last wins.
- A book that was removed on one device leaves the other, unless it was read there later.
- A book leaves the browser without a removal only if the server says `no_item`. A 404 of an older server, or an empty answer, removes nothing.
- Each request names its account. If another member signed in in a second tab, the server refuses the request.

## The first drawing

On Windows, a browser that has not seen Folio before needs some seconds to compile its graphics programs. The page cannot answer during that time if Folio draws too early. Thus `graphics.js` runs the first pass as "compile, do not draw" and waits in the background. `realm.js` holds Folio's frames until then.

The floor and the wall behind the shelf use one program that Windows compiles again at its first use (1.4 seconds). A book that opens from the library does not show them, so it does not wait for them.

## Security

- The files come from one commit. The checksum covers all of them. A file that does not match is not installed.
- The content policy of the reader lets it talk to the library only. It cannot send a book to another server. Folio's catalogue of other libraries is thus switched off.
- Members only: without a session, `/reader/` answers 401.
- An EPUB becomes typeset pages. Its scripts do not run.

## Use a newer Folio

1. Read the new commits of Folio.
2. Change `COMMIT` in `babel/reader_engine.py`.
3. Download the archive. Compare each file with the git tree of the commit, then put the result of `content_of` in `CONTENT`.
4. Look at what our modules use: `folio.reader`, `folio.shelf`, `folio.ui`, `folio.stage`, `folio.titles`, the exports of `js/store.js`, and the element names in `index.html`.
5. Run the tests. Then open real PDF, EPUB and text files in Chrome and Safari, on a computer and a phone, light and dark.

The version is in the address, so browsers take the new files at once. An open tab can finish with the old page if the commit is the same. After a new commit, it must load the page again.

## Limits

- MOBI, AZW3, FB2 and DjVu files have no **Read** button.
- The reader needs WebGL 2 and import maps (Chrome, Edge and Firefox of 2023 or later, Safari 16.4 or later). Other browsers keep the old behaviour.
- If a newer Folio sets texts in another way, marks in a text that was set by the old version can be in the wrong place on a second device.
