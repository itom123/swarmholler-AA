# The reader

One click on **Read** opens a PDF, an EPUB or a text file inside The Library of Babel. The tab **Reading** shows the books that the member opened. The engine is [Folio](https://github.com/proclus381/folio). The library adds the one click, the account and its own look.

The browser does the work: it draws the pages and sets EPUB and text files as books. The server sends files and keeps a small record for each book. It also prints the few EPUB files that lose content in new type: their [original pages](#original-pages).

## Licence of the engine

**Folio has the licence GPL-3.0** since commit `ea1160e36cd8` of 26 December 2026. Older versions have no licence text. On 27 December 2026 the owner decided to take the newer versions under this licence.

- **The updater accepts GPL-3.0** (`OPEN_LICENCES` in `tools/reader_upstream.py`). Any other new licence still stops a version. If you do not know a licence, ask the owner.
- **Our files that run together with Folio are under GPL-3.0 too:** `babel/reader/` and `babel/frontend/src/reader-glass/`. The text is in `babel/reader/LICENSE`. Before you copy code from another project into them, make sure that its licence permits this.
- **Each member can get the licence and the source.** The first line of the reader page names both, with the exact commit. The server gives `LICENSE` and `COPYRIGHT` of Folio, and `library/LICENSE` for our files. Do not remove this (`notice` in `babel/reader_engine.py`).
- **Folio's files are not in this repository.** Do not add them, and do not add extracts or patches of them. `babel/reader/` contains only files that we wrote and the licence text. `test_babel_reading.py` fails if another file is there. Thus updates stay simple, and it stays clear which code is whose.
- The server downloads one fixed version and gives it to signed-in members only. It leaves out what no member needs, for example Folio's desktop app (`UNUSED` in `babel/reader_engine.py`).
- `BABEL_READER=0` in `babel/.env` switches the reader and the original pages off. **Read** then opens a PDF in a new tab, as before.

## Parts

| Part | Task |
| --- | --- |
| `babel/reader_engine.py` | Downloads Folio at one commit into `babel/data/reader/`, compares it with a checksum, builds the reader page, and serves the files at `/reader/<version>/` |
| `babel/reading_shelf.py` | The record of each book for each member: `GET`, `PUT` and `DELETE /api/v2/reading/<item>`. The record of the original pages has the address `<item>.pages` |
| `babel/original_pages.py`, `pages_lane.py` | The state of the [original pages](#original-pages) of each EPUB file, and the lane of the worker that prints them |
| `babel/epub_source.py` | Reads an EPUB file and decides if it needs its original pages |
| `babel/epub_print.py`, `press/` | Prints an EPUB. Our two scripts for the closed Chrome |
| `babel/closed_browser.py` | A Chrome that [reaches nothing outside](SECURITY.md#original-pages-in-the-library-of-babel) |
| `babel/reader/` | Our modules inside the reader page |
| `babel/frontend/src/library/reader.ts`, `ui/Reader.tsx` | The controller and the view in the library page |
| `babel/frontend/src/reader-glass/` | [The glass of the controls](#the-glass-of-the-controls) in the reader |
| `tools/reader_upstream.py`, `tools/issues.py` | Bring [newer versions of Folio](#newer-versions-of-folio) |
| `babel/translator.py`, `translation_api.py`, `typefaces.py` | The words and the typefaces of a [translation](TRANSLATION.md) |
| `babel/xray.py` | The index of people, places and terms for the [X-ray](XRAY.md) |
| `babel/echoes.py` | The words that return in a book, for one [translation](TRANSLATION.md#echoes) each |
| `babel/precedent.py`, `precedent_shelf.py` | The [names as a published translation prints them](TRANSLATION.md#names-as-published) |
| `tools/reader_check.py`, `reader_check.mjs`, `reader_answers.mjs`, `made_up_books.py` | The CI check: read made-up books in Chrome |

| Module in `babel/reader/` | Task |
| --- | --- |
| `realm.js` | One storage for each account. No service worker. The reader rests while it is not on the screen. |
| `source.js`, `pdf.js` | A large PDF is read in pieces of 256 KB, so it opens before the full file is there. |
| `painter.js` | Lends such a book to the [painter in the background](#the-painter-in-the-background) |
| `store.js`, `files.js` | Stand between Folio and its database, and know which file each book was made from |
| `place.js` | Decides when a book is sent to the account and taken from it |
| `account.js`, `ledger.js`, `merge.js` | Talk to the account, keep what it had last, and join two versions of a book |
| `books.js` | Brings a book, dresses it and opens it |
| `jacket.js` | Puts [the cover of the library](#the-cover-of-the-book) on the 3D book |
| `forms.js` | The names of the [two forms of a book](#two-forms-of-a-book) |
| `print.js` | Asks the server for the original pages and follows the print |
| `change.js` | The control **Text / Original pages**, and the change of form |
| `manuscript.js`, `repack.js` | [Prepare a copy of an EPUB](#how-an-epub-is-set) for the engine |
| `prints.js` | Finds the [page numbers of the print](#the-page-numbers-of-the-print) in it |
| `setter.js` | Our rules for the page, in the worker of the engine |
| `sorts.js`, `chinese.js` | Bring the [signs of the title page and the page of rights](#signs-of-the-title-page), and the rules for a list of contents in Chinese |
| `numbers.js`, `labels.js`, `printed.js`, `quote.js` | Name the pages, find a printed page, and copy a quotation with its page |
| `links.js`, `anchors.js` | [Links in a book](#links-in-a-book): what a tap does, and where the links are on a page |
| `tracer.js`, `trail.js` | Find the links of an EPUB, in a worker of their own |
| `passage.js` | Finds the words of a page in the other form |
| `frame.js` | Shows the [print, not the paper](#on-a-phone) on an upright phone |
| `graphics.js` | Compiles the graphics programs before the first drawing |
| `light.js`, `marks.js` | Put the [light of the room](#the-light-of-the-room) on our glass, and our colours on the marks in the pages |
| `desk.js`, `table.js` | [The light on a notebook](#the-light-on-a-notebook) |
| `pen.js`, `nib.js`, `curves.js`, `fair.js`, `shapes.js` | [The stylus and the mouse, steady lines and even shapes](#the-pen) |
| `tools.js` | [How the tools look](#how-the-tools-look) in the bar |
| `hand.js`, `hand.webp` | [The tool at the pointer](#the-tool-at-the-pointer) |
| `film.js`, `strips.js`, `tabs.js`, `sheets.js` | [Sticky strips](#sticky-strips): their place on the page, the tool, the strips of the open and the closed pages, and the sheet of film itself |
| `fringe.js` | [The strips at the edge of a phone](#the-strips-at-the-edge) |
| `tablet.js` | The [notes of the tablet](PAPER.md#in-the-reader) as a layer of the pages |
| `lights.js` | The colours of highlighters, for the reader and for [notebooks](PAPER.md#notebooks) |
| `tied.js`, `slip.js` | The notes of the tablet [in an EPUB](PAPER.md#in-an-epub): their place at the words and in the margin, and the slip that shows small handwriting large, or the original of a translated sentence |
| `translate.js`, `caps.js`, `flow.js`, `wording.js`, `fit.js`, `lines.js`, `typeface.js`, `visible.js`, `straight.js`, `overprint.js`, `placed.js`, `tongues.js`, `published.js` | [The translation](TRANSLATION.md) in the lines of a page |
| `beyond.js`, `excerpt.js`, `seek.js` | [Beyond the open book](DEEP_INDEX.md#beyond-the-open-book): the glow of the loupe, the finds under it, and the opening of a book at a line |
| `own.js` | [The pages of your other books](BOOK_PAGES.md), under the finds of the open book |
| `xray.js`, `names.js`, `marking.js`, `nameline.js`, `namecard.js`, `namelist.js`, `doors.js`, `pearl.js` | [The X-ray](XRAY.md): the names on a page, their marks and their cards |
| `signs.js`, `knobs.js` | A sign with two presses, and the parts of its settings |
| `about.js`, `deeper.js` | [The window "i"](#the-window-i) in levels |
| `level.js` | [The stacks below a page that turns](#the-stacks-below-a-page-that-turns) |
| `glance.js` | [A look at the edges](#a-look-at-the-edges) of the book on a phone |
| `rotate.js` | [A screen that turns](#a-screen-that-turns): the book, the edges of the screen and the pages |
| `pace.js` | Fewer pixels for a page that moves, if a [phone or a tablet is slow](#a-slow-phone-or-tablet) |
| `whole.js` | [Full screen](#full-screen), and a display that stays on while a member reads |
| `stay.js` | [The last page](#the-last-page): what counts as the place of the member |
| `relay.js` | Finds the same page after a change of type |
| `bookmark.js` | [Bookmarks](#bookmarks): the answer of the flag |
| `ribbon.js`, `silk.js` | [The ribbon](#the-ribbon) in the book: its shape on the page, and its cloth and shadow |
| `shelf.js` | Tells the library page about [the shelf](#the-shelf), and does what the member asks for there |
| `keys.js` | The space bar and Enter press the control that has the focus. They do not turn the page at the same time. |
| `parts.js` | The list of controls that a member may see |
| `boot.js`, `skin.css` | Start and look |

Folio's own files do not change. An import map replaces two of its modules, `js/store.js` and `vendor/pdfjs/pdf.min.mjs`, with ours. Ours load the original with `?engine` at the end of the address. An import map does not work in a worker, so `numbers.js` gives the worker of the typesetter another address, and the server gives each worker our `pdf.js` at the address of Folio's (`IN_WORKERS` in `reader_engine.py`).

Folio marks all matches of a search again for each match on a page that it did not read yet. A letter that stands everywhere thus stopped the tab. `markOnce` in `boot.js` lets Folio mark them one time for each page that arrives.

## How a book opens

1. The pointer on **Read** starts the reader in a hidden frame.
2. The click shows the cover at once. It flies from its place on the page to the middle.
3. A PDF of more than 6 MB opens from its first pieces. The rest follows while the member reads, and no piece comes twice. Other files arrive in full first, and the page asks for them while the reader starts. The browser sets an EPUB or a text as a book. An EPUB that needs its [original pages](#original-pages) arrives as a PDF.
4. The title, the author and the cloth colour come from the library, not from the file. If the title changes there, the shelf and an open book show the new one without a reload.
5. The book opens at the last place, without the shelf behind it.

The second time, the book is already in the browser and opens at once. If the library has [a new edition](#a-new-edition-of-a-file), the browser fetches it first. Without a connection, the edition that is there opens.

## The painter in the background

Folio paints the pages of a PDF in a worker, so that the page that turns does not wait. In Safari it paints them on the main thread, because Safari does not need the worker. For this, Folio sends the file to the worker. A PDF of more than 24 MB is not one file for us: it is read in pieces. Thus the worker gets the book in another way:

1. `store.js` gives Folio an object with the size of the book and its source, not a file.
2. `painter.js` sends the worker a line to the page (a `MessagePort`) and a small file with the name of the book.
3. In the worker, our `pdf.js` knows this name. It asks the page for each part of the book through the line (`lend` and `Borrowed` in `source.js`).

- **No piece comes twice from the server.** The worker uses the pieces that the page has. If the full copy is in the browser, the parts come from this copy.
- **The painter asks for pieces of 32 KB.** To open a book, `pdf.js` looks up the last page. In most scans it goes through the entries of all pages for this, and they stand between the pictures. With pieces of 256 KB, a painter then had almost the full file in memory. With 32 KB, after the first page turns, the two painters of a scan of 112 MB together had 16% of it, and those of a scan of 44 MB had 52%.
- **A book of more than 150 MB gets no painter.** This is the limit of Folio (`LARGE`) for the memory of a phone. Its pages come from the main thread.
- **If the painter does not work,** Folio writes `painter` and the reason to the console, and paints on the main thread. The book stays readable, but the pages turn less smoothly.

**What it gives.** On 31 December 2026, a fast PC turned nine pages in each of four real scans. Without the painter, two of the books lost 2 to 4 frames at each turn, and the other two almost none. With it, three books lost none, and one lost 1 frame or fewer at most turns. With a processor that is 4 times slower, one book still lost half of the frames that it lost before. A real phone was not tried.

`test_reader_painter.mjs` checks the way of the pieces. The part `pieces` of `tools/reader_check.mjs` opens a scan of 29 MB in Chrome, from the server and from the copy in the browser.

## The cover of the book

The 3D book has [the cover of the library](../babel/README.md#covers), so it is the same book on the page and in the hand. `jacket.js` gets the picture once and gives it to Folio. The cloth of the back and the spine has the main colour of the cover, and the lettering on it is light or dark, whichever is easier to read.

- **Only the drawing changes, never the record.** Folio's `coverMode` also decides at which page a book starts. If the module stored it, the notes and the last page of each member would move by one page. Thus the cover goes on the `look` of the moment, not on the stored `meta.look`. `test_reader_jacket.mjs` checks this.
- **If no picture is available for a book,** the host draws [the same jacket as the shelf](UI.md#10-design-rules) at the book's aspect ratio. Only a cloth that the member chose goes back to the shelf, as `chosenCloth`. Ignore `cloth` from old shelf snapshots: it can be an automatic colour. When the reader connects it supplies the member's choice from the original record. Existing books use the current layout and labels the next time the updated page displays them. No cover job, upload, page reset or rewrite of saved books is necessary.
- **A book on the Reading shelf gets a designed jacket** if it has no real cover. Read is the only action that puts a book there. The reader sends nothing special: the worker finds these books on the shelf ([Jackets](../babel/README.md#jackets)).
- **A new design goes on by itself.** The engine keeps a book that it built, and it builds the first books before our modules start. Thus `freshen` compares the cover that a built book has with the cover of the library. If they differ, the front, the spine, the back and the inner boards change together. This occurs before a book opens, and also in an open book when the library page gets the news. The panel of the book shows the same cover, cloth and spines, because `openDetails` and `bookLooks` get the look that is on the book (`lookOf`), not the record. The new picture must be there first. If it does not come, the book keeps the look that it has.
- **The choice of the member wins.** The stamped cover or a picture of the member is `look.own`, and it stays. A cloth on the cover of the library is `look.dyed`: the cover still follows each new design, and only the spine keeps the cloth. To select the cover picture is to select the cover of the library again: both marks go, and the book starts at the same page as before (`look.home`).
- **`window.event` tells a choice from a decision of the engine.** A mark that a listener sets and a microtask removes does not work: after a real click, the microtask runs before the engine gets the click. It works only for a click from a script, so tests with such a click did not find this fault. Until 30 December 2026 no choice was stored for this reason.

## Original pages

Folio sets an EPUB in new type. Most books lose nothing, but formulas, pictures in tables and fixed pages do not survive this. The server prints such a book once, in the layout of its publisher, as one PDF. The reader opens it like any other PDF. The download stays the EPUB.

**One of these signs is sufficient** (`epub_source.py`):

- The file says that its pages have a fixed layout.
- At least 3 formulas (`math`).
- At least 5 different pictures in the cells of tables.
- More than 60 pictures, with fewer than 45 words for each.
- At least 3 `pre` blocks, or 20 `code` parts with program signs.
- Folio leaves out at least 3 different pictures that stand inside sentences.
- Folio leaves out more than 3% of the words.
- Folio cannot set the book.

For the last three, the server lets Folio set the book and compares the result with the file. Folio's code runs on the server only for this, in a closed Chrome.

On 25 December 2026 the library had 388 EPUB files. 14 of them needed their original pages. All 14 were printed, each in 4 to 30 seconds.

**The print:**

- Text flows on pages of 6 × 9 inches. A page with a fixed layout keeps its size. In a book of pictures, the pages have the shape of the pictures.
- The book keeps its own typefaces. A table or a formula that is too wide becomes smaller, so the paper does not cut it.
- In a book of text the cover comes first, also if no page of the file shows it. The list of contents and the links work.
- One print is sufficient for all members, and for all items with the same file.

[babel/README.md](../babel/README.md#original-pages) has the order of the work, its limits and its settings.

**The form that opens:**

1. The form in use. This is the form with a place, a bookmark or a note. If both forms have one, the later place decides.
2. If no form is in use: the original pages for a book that needs them, and the text for all others.

**The print never keeps a member from the book:**

- The server did not look at the file yet: it looks at this file first, while the browser fetches the text. The book opens at most one second later than the text alone.
- The server prints: the cover shows the progress and one button, **Read as text**. The print goes on if the member uses it.
- There is no print, because the server has no Chrome, the file is locked, or three attempts failed: the book opens as text.

## Two forms of a book

For Folio, the text and the original pages are two books: `<item>` and `<item>.pages`. Bookmarks and notes belong to the pages of one layout, and the other layout has other pages. Thus the browser, the account and the rules for [two devices](#two-devices) treat each form as a book of its own. No note has to be converted, so no note can get lost.

For the member it is one book:

- **The shelf shows it once,** in the form that was read last.
- **"Aa" changes the form.** Each EPUB has the control **Text / Original pages** there. If the pages of a book are not printed yet, the server prints them now, and the control shows the progress.
- **The place goes along.** The other form opens at the same words. If they are not found in 12 seconds, it opens at the same share of the book. The way back leads to the exact place if nobody turned a page.
- **Bookmarks and notes stay** with the form in which they were made. They are there again when this form opens.
- **The binding, the paper and the shelf** are the same for both forms.

## How an EPUB is set

The engine makes a good page from clean text, but an EPUB file is not clean. `manuscript.js` prepares a copy of each EPUB before the engine reads it, and `setter.js` adds our rules to the engine's typesetter. The measure is a well printed scholarly book.

| Fault in the file or in the engine | What the reader does |
| --- | --- |
| Text that a browser hides (`hidden`), such as "page vi is blank" | Leaves it out |
| Covers, half titles and title pages become chapters | They are no chapters. Our own title page takes the subtitle, the editor and the translator from them. A front page that tells about the author stays |
| The copyright page is a chapter, or is lost | Stands behind the title page, in small type. Long picture credits go to the end of the book |
| A licence note at the end of each chapter | Said once, on the copyright page |
| "Dedication" or "Epigraph" as a heading that no printed book has | A page without a heading |
| "Introduction The Great Quay", "1 The Quay" | The label stands over the title, and the list of contents has a point between them |
| Each section begins a new page | Chapters begin a page, sections run on. The [page numbers of the print](#the-page-numbers-of-the-print) tell which is which: chapters begin a printed page nearly always, sections about one time in five. Without such numbers, all listed headings begin a page |
| Notes begin at 1 on each page | They have the numbers of the book |
| No line between text and notes in some styles | A fine line, in each style that we offer |
| Stanzas without a gap | The gap of the file stays |
| A list of contents with a few lines on its second page | It comes closer together and stays on one page |
| A picture that moved to the next page made the engine lose its place, and the book did not open | The page goes on after the picture |

Text is only moved or left out by these rules. `test_reader_prints.mjs` checks them with made-up files.

**Editions.** `text.edition` in the record says by which rules a text was set: 0 is the engine alone, 1 the first version with printed numbers, 2 the present rules (`EDITION` in `manuscript.js`). A book of an older edition is set again at its next opening. The engine moves the place, the bookmarks and the notes with their words. For this, each paragraph must keep its number: the rules mark a paragraph that has to go, and the setter leaves it out after the engine has counted. Another device first sets the book in its old edition, so that the notes find their pages, and then moves them. Thus the setter must stay able to make each older edition exactly.

### Signs of the title page

The engine loads Chinese type in packs, and only the packs with the signs of the chapters. The title page and the page of rights have more signs: the translator, the publisher, an address. The engine printed a sign that was not loaded as "*". `sorts.js` collects the signs of these pages and the names in the package, loads their packs, and gives the type to the engine before it sets the book. This is also right for a book in Latin letters that names a publisher in other letters. Without a network the book opens as before.

In a Chinese list of contents the engine removed the space between the number of a chapter and its title. The space stays now, but not between two single signs, which are one word ("前 言"). In simplified Chinese the list has the heading "目录" and the notes "注".

`test_reader_sorts.mjs` checks this with made-up names.

## The page numbers of the print

Many EPUB files name the pages of the printed edition, so that a reader can cite them. The reader finds these numbers in the books of all publishers, and sets such a book with them (`prints.js`, `setter.js`).

**On the page:**

- **Only the outer margin has numbers.** The number of each printed page stands beside the line in which the page begins. There is no sign in the text, and no number over or under it: the owner found both disturbing.
- **All other places name the printed page:** the bar, the slider, the list of contents, the bookmarks and the notes, for example `105`, or `104–105` if two printed pages meet on a page. A page that is not in the print, such as our title page, has its own number in brackets.
- **Go to page** takes a printed number, also a Roman one, and opens the page on which it begins.
- **Words that are picked up** show their printed page beside the quotation marks. One tap copies them with a note in Chicago form: “words” Author, *Title* (Publisher, Year), page. The notes of a book are copied in the same form.
- **No number stands in the text.** Some files have the number a second time in a part that a browser hides. All such numbers go, also those of pages that are out of order.
- **On a phone** the view leaves room for the numbers. They would be outside otherwise.
- The numbers are drawn without letters behind them. Search, copied words and the change of form do not meet them.

**What counts as a page number.** `prints.js` looks at these signs in this order, and takes the first one that passes:

| Sign | Condition |
| --- | --- |
| The list of pages of the publisher (`page-list`, `pageList`, `page-map`) | At least 8 numbers, 90% of them rise, and they cover 40% of their range |
| `epub:type="pagebreak"`, `role="doc-pagebreak"` | The same |
| A class such as `pagenum` | Also: 75% rise by exactly one, they cover 80% of their range, there are 20 to 1500 words between two of them, and they do not begin again |
| The name of an anchor, such as `page_12` | The same. A short name such as `p12` needs more: Roman numbers before it, or a number that is left out. A converter that counts leaves out none |

- **The index of the book is the witness.** If its links lead to other pages than they say, all signs of the book are refused.
- **Four figures with a zero in front** (`page0012`) count the pictures of a scan. They pass only if the index agrees.
- **A page out of order** is a picture that was moved. Its number is left out, because the words behind it belong to another page.
- If nothing passes, the book has our own page numbers as before.

On 28 December 2026, 294 of the 389 EPUB files in the library had such numbers. In 171 of them the index has links, and all agree. All of these books were set, and the numbers go back only where the engine moved a picture to a later page: this page has the number of the picture.

**How it is set.** The engine sets a book in a worker. `numbers.js` starts `setter.js` in its place, which loads the engine's worker and adds to its class `Book`. The marks go through the engine as letters that no typeface has, so each stays at its word. The EPUB file does not change.

`test_reader_prints.mjs` checks the signs, true and false. The Chrome check `printedPages` reads a made-up book.

**Limits:** Original pages have no numbers in the margin. If the engine puts the notes from the end of a book under the text, the printed pages of these notes are not there. A picture page without words has no number of its own.

### The page names in a PDF

A PDF can name its pages. The reader uses these names, but not if a program made them (`labels.js`):

| Names | The reader shows |
| --- | --- |
| `000106.pdg`: the numbered pages of a DuXiu scan | `106`. In both such books of the library, the number is the printed page number (compared on 30 December 2026) |
| Other file names, such as `cov001.pdg` or `docu0333.JPG`, and each other name in such a file | The number of the page in the file, in brackets if other pages have a name |
| `A` to `Z`, then `AA` to `ZZ`, and so on, up to four letters or more | The same |

The record of the book keeps the names of the PDF, so books that are open on other devices need no change. The Shelf counts to the last page that has a number: `9 of 520`, not `9 of Back Cover`. A long name ends with dots before the menu button.

## Links in a book

A link that the publisher put into a book works: an entry of the contents, a number in the index, a cross-reference, an address on the web.

**What the member sees:**

- **The page keeps its print.** A link has no mark of its own at rest. Under a pointer, or below a finger that stays, it gets a soft wash in our accent colour.
- **A link in the book goes there at once.** The bars then show, with the button **Back** to the page with the link. After several links, Back goes back one at a time.
- **An address outside asks first.** The box is the library's own dialog (`ui/Leaving.tsx`). It shows the true address, with the name of the site in bold, because the words of a link can say something else. **Open** uses a new tab, and the site does not learn which page it came from.
- **The box is glass over the book.** The kit pictures only the library page, and the book is in a frame. Thus the reader gives its last picture along (`outside`), and `Leaving.tsx` lays it on the page below the reader while the box is open. Each button lights the glass where it is pressed, and the blue of the main button takes the [light of the room](#the-light-of-the-room), as in all dialogs of the reader and the shelf.
- **On a phone,** a finger may miss a link by 16 px. In the parts of the screen where a tap turns the page it is only 3 px, so that a turn stays a turn. A finger that moves does not follow the link.
- **A tool in the hand draws,** also on top of a link. A ribbon, a strip and a tablet note come before a link.

**Where the links come from:**

| Book | Source |
| --- | --- |
| PDF, [original pages](#original-pages) | The link areas of the file, read only for the pages that are open |
| A contents page of a PDF without links | The list of contents of the file. At least 3 of its titles must stand on the page, in its order |
| The contents page that the engine sets | The same list |
| The text of an EPUB | `tracer.js` |

**How the links of an EPUB are found.** The engine sets an EPUB again and drops its links. `tracer.js` reads the file a second time. In this copy, each element has a made-up language, because the engine keeps the language of each word. Thus `trail.js` knows where each word of the file went: the number of its paragraph, and how many letters stand before it. The engine keeps the same two numbers for each line of the set book (`map.lines`). `anchors.js` puts the two together and looks for the letters of the link on the page.

- **The set book does not change.** The copy is only for the search, so no page, place or note moves, and there is no new [edition](#how-an-epub-is-set).
- **Nothing is stored.** The search runs each time that a book opens, in the background.
- **Rather no link than a false one.** If the copy and the book differ in more than 1% of the paragraphs, or if the lines do not fit, the book has no such links. In a table, only words that stand there once are a link.

**What is not a link:** an address that is not `http`, `https` or `mailto`, a script, a file on a disk, an area that covers half of the page or more, and a target that is not in the book. The page then takes the tap as usual. The library page checks each address again.

On 30 December 2026, 659 PDF and 378 EPUB files of the library had links inside the book. In a test of 392 EPUB files with 353,848 such links, 98.9% were found on the page. Of the 300,612 that lead to a page number of the print, 98.6% led to the page with that number. The others that were examined mostly lead to a note, which the engine prints on the page of its call. In 3 files the search found no links, or the lines did not fit.

**Limits:** Links that are only a script of the PDF do not work (51 files). A heading that links back to the contents is no link. A note number in an EPUB is no link, because the note stands on the same page.

`test_reader_links.mjs` checks the rules. The Chrome check `links` follows links in an EPUB and a PDF.

## The last page

**A book opens at the page that was on the screen last.** The member does nothing for it. It does not matter how they came to the page: an arrow key, the slider, a page number, the contents, a search or a bookmark.

- **A jump counts at once.** Folio takes a jump for a short look, and keeps the page before it as the place until some more leaves are turned. `stay.js` puts our own rule in its place. The button **Back to page …** stays until the member reads on.
- **The page to come counts.** While leaves are in the air, the place is the page where they land.
- **A phone shows one page of the two.** If the book is opened on a wide screen and nobody turns a page there, the phone gets the same page again.
- **A book that is closed while it still opens** keeps its place.
- **Another type** keeps the words of the page (`relay.js`). The pages before the first chapter have no words, so they keep their number. Folio alone would go back to page 1 from there.
- **When it is saved:** in the browser 0.6 seconds after the page came to rest, and in the account at most 3 seconds later. A tab that is hidden or closed saves at once. If a tab or a device dies, the other devices are thus at most 4 seconds behind.

`test_reader_stay.mjs` checks the rule. The Chrome check goes to a page in four ways, leaves the book, opens it again and compares the page. It also does this with a reload, a tab that dies, and a phone. The first tab leaves its book before the last two, because each open book draws all the time and makes a computer without a graphics chip slow. A tap sends both its events at once: if the second one waits for a slow page, Chrome takes the tap for a long press.

## The stacks below a page that turns

An open book has a stack of leaves on the left and one on the right. Folio counts a leaf on its new stack only when it lands. The two stacks then change their height in one picture, and both pages jump by up to 2 pixels. Only books with very stiff leaves did not do this.

`level.js` counts a leaf in the air by its share of the way, so the stacks change while it moves. At the moment when it lands, nothing changes.

- **The stacks move in steps of 0.04 mm or less.** Nobody sees such a step, and a phone does not have to calculate the book again for each picture.
- **Measure this after a new version of Folio:** follow a point of a page that lies still, picture by picture. It must not move by more than a quarter of a pixel when a leaf lands. `test_reader_level.mjs` checks the count.

## Bookmarks

The flag in the bar, or the key B, sets a bookmark at the pages that are open.

- **The flag belongs to the open leaf.** Its left and right page have one bookmark, also on a phone that shows one of them.
- **The flag is red** where a bookmark is. The same pages have a flag on the book, in the slider of the pages and in the notes.
- **A message tells the result.** It comes after the browser stored the change. Then the change goes to the account at once. Without a connection, the reader sends it later.
- **If the browser cannot store the change,** the flag goes back to its state before, a bookmark that stays also keeps its name, and the message says so. The same is true if the book left the shelf on another device.
- **Quick presses** give one message, for the last press.

`test_reader_bookmark.mjs` checks the flag. The Chrome check sets a bookmark, loads the book again, and opens the bookmark from the shelf.

### The ribbon

Each bookmark is a silk ribbon that is folded over the head of its leaf. Folio has a flat strip of paper there. The strip was one plane, but a page is round near the spine: the page cut the strip, and only a part of it showed.

- **The ribbon lies on the page.** Each of its points takes its place from the points of the leaf (`surface` in `ribbon.js`), 0.16 mm above the paper. Thus the page cannot cut it, not at the spine and not while the leaf turns.
- **Between closed pages** the ribbon has no lower part, so nothing can come through the leaf above it.
- **Its size is small:** 7 mm wide, 12 mm above the page, 6 mm on the page. The part on the page stays above the first line of print.
- **The cloth takes the light of the room.** It uses Folio's own material (`makeSkin`), so each lamp and each weather shines on it. The weave, the seams and the soft sheen are ours. The silk has little gloss, because a desk lamp makes a glossy ribbon pale.
- **It has a shadow** on the page and behind the part that stands out. The shadow behind goes away while the leaf stands upright.
- **What Folio does with a flag stays.** Its mesh is still there, but nobody sees it. It carries the ribbon, says where a tap hits, and rises after the first tap. `bindInSilk` gives the ribbon's size to `FLAG`, so that the book leaves the correct room above it.

At rest, 26 ribbons take 0.01 ms for each picture: a ribbon is laid again only if its leaf moves. `test_reader_ribbon.mjs` lays ribbons on flat, round and hollow pages on both sides, and checks that no point goes into the paper.

## The shelf

The tab **Reading** (`/read`) is a page of the library, not of Folio: `babel/frontend/src/views/reading/`. Folio draws a book only while the member reads it.

- **First the last book,** with one main button. **Continue** opens the same page.
- **One line for each book** shows the part that was read and where the bookmarks are. A bookmark in the line of the last book opens that page. For each other book, the bookmarks are in the menu of the three dots. A reload then opens the last page, not the bookmark again.
- **Covers stand in rows,** each in its own shape and on one line. They are [the covers of the library](UI.md#10-design-rules), like on all other pages. There are no ledges below them.
- **Groups, search, shelves and order** work together. A group without books does not show.
- **Shelves of the member** are in the menu of each book and in the menu of the page. They are the same shelves as before.
- **Select** in the menu of a book starts a selection. Then a click selects, and Shift selects a range.
- **Remove from Reading** takes the book away at once and offers Undo. The account loses the book and its notes when the notice goes away, or when the tab closes.

**How the page knows the books.** The reader makes one small card for each book (`cardOf` in `shelf.js`): the name of the page as the reader shows it, the part that was read, the bookmarks, the shelf and the cloth. It sends the cards after it asked the account, and again after each change. The browser keeps them (`library.shelf@<account>`), so the page shows them at once at the next visit. The page never calculates a page number and never writes a record. `place.js` stays the only way to the account.

**The light.** The page stands in [the light of the room](#the-light-of-the-room). While the reader rests, Folio draws nothing. Thus `light.js` has its own clock for the time in which a lamp comes on. The menu of the lamp has the lamps, the weather and the walls. The finer settings are in the reader, as before.

A tab with the page from before the update still asks the reader for Folio's shelf. `shelf()` in `books.js` is there only for this.

`test_reader_shelf.mjs` checks the cards, and `test_page_logic.mjs` checks the groups and the search. The Chrome check opens books from the shelf, removes one and takes it back, and measures the contrast in 15 lights.

## What is kept where

| What | Browser | Account |
| --- | --- | --- |
| The file, the pages that were set, small pictures | Yes | No |
| Place, bookmarks, typesetting, binding, shelves | Yes | Yes |
| Highlights and handwriting | Yes | Yes, up to 6 MB for each book |
| Light, wall and tools, and how the room looked last | Yes | No |

- Each of the [two forms of a book](#two-forms-of-a-book) has its own file, place, bookmarks and notes.
- The databases have the account number in their name, for example `folio-library@7`. A second account in the same browser has its own shelf.
- **Signing out removes the books from the browser.** This occurs only if the account has everything. The reader compares each book and its notes with the account first. If something is missing there, the books stay until the next sign-in.
- The record goes to the account 3 seconds after a page turn, 4 seconds after a note, and when the member leaves the book.
- The record shows which books a member reads. The pages do not show it to an administrator, but the database contains it.

## One file, one place

A file can be in the library several times: for example, a public book and the member's own item with the same file. For the member it is one book. Thus the record belongs to the file (its SHA-256) and not to the item. The table `reading_shelf` has the key member, file and form.

- **The reading name** is the id under which the reader of a member knows a file (table `reading_names`). It is written once: with the first record, or when an own copy is stored while a public item with this file is there. Then it is the id of the public item. The page gets it as [`readsAs`](../babel/README.md#one-file-one-entry).
- **Thus nothing has to move.** The own copy, the public book, a copy in the trash and a restored one have the same place and notes. A device that was away can send its notes under the id that it knows.
- **Two names in one browser.** A browser can have the same file under two ids, for example from the time before the own copy. Each answer to a write contains the reading name. The browser then keeps both books, gives both the same record, and shows one of them. It deletes neither, because another tab can have notes in it that are not sent. For the account they are like two devices: each has its own line in `writes`.
- **An address leads to a file.** `/api/v2/reading/<name>`, `/api/v2/items/<name>/download` and `/pages` take the reading name, or the id of an item that the member has or could see before. If the member can no longer see that item, they use another item with the same file that the member can see. If there is none, the answer is `no_item`.
- **Nobody learns of a private item.** Two members with the same file have two names and two records. The id of an item that was never public leads other members to nothing.
- **Deleted for good:** the records of a member go with the last item that has the file: an own one (also in the trash), a public one, or the one that gave the name. The database does this itself (trigger `reading_goes_with_the_last_item`), so each way to delete an item cleans up.
- **An item gets another file:** see [the next section](#a-new-edition-of-a-file). The file that stays with the member gets a new reading name. The same is true if an item goes away and returns with another file. A name must never lead to another file.
- **Limits:** if the member already reads the new file as another item, the records of the old file stay with the old file. They come back with that file. If an own copy is deleted for good, its id leads to nothing. Notes that a device made under this id and did not send go away with the copy.

### A new edition of a file

The Reading Room sync replaces the file of an item if it changed in Google Drive. **No note may move or get lost by this.** Thus the sync compares the two files before it replaces one (`editions.py`). It looks only at the pages on which a member has notes or bookmarks:

| File | The pages are the same if |
| --- | --- |
| PDF | both files have the same number of pages, and each page with a note has the same size and the same words. A page with the same pictures and at least the old words is also the same: a scan can [get its words later](../babel/README.md#full-text-of-a-scan). |
| EPUB | all parts are the same, without the package data and the cover |
| Text, and each file that cannot be compared | never |

- **The pages are the same, or the member has only a place in the book:** the record goes to the new file. The next opening shows the new edition, with the same place and the same notes.
- **The pages are others:** the member gets the old edition as an own private item before the new one arrives. The notes stay in it, on their pages. If the member kept the book in their vault, this item takes its place there. The new edition is in the library as usual, without notes.

**The browser** notes the file of each book (`library.file.<id>`). If the library has another file, it asks the account first. If the record belongs to an edition that the member still has, the browser sends all notes there, removes the book, and starts the new edition without notes. If not everything can be sent, the old edition stays.

**Each request names the file of its record** (`?file=<sha256>`). So a device that was away writes to the edition that it read, although the item has another file now. The table `file_editions` knows which file followed which one, also if the device missed several. The server uses this only for files that the member has a record of. It tells nothing about other files.

**Limit:** the server can only protect notes that it has. A device can have the first notes of a book, not sent, while the edition changes. These notes go to the same page numbers of the new edition.

`test_reading_room.py` checks the comparison and the sync, `test_reader_sync.mjs` and `test_babel_reading.py` the devices.

### Records from before the vault

Before the vault, each item had its own record. The first start with the new tables moves the records to the files (`move_to_files`). If a member has two records of one file, they become one: the notes and bookmarks of both, and the place that was read last. If the two do not fit together, the later one counts: the book was set with other pages, a record is damaged, or the notes of both are above the limit. Then the old table stays in the database as `reading_shelf_of_items`, so that nothing is thrown away.

`test_babel_reading.py` checks these rules.

## Two devices

Each browser keeps the record that the account had last (`ledger.js`). It compares its own book with that record, and also the record that it gets. Thus it knows which side changed something:

- **Only one side changed it:** that change stays. This applies to the place, each bookmark, the shelf, the binding and each page of notes.
- **Both sides changed it:** the later change stays. Bookmarks of both stay. If both wrote on the same page, the page gets the notes of both.
- **A slow account does not hold a book back.** The book waits at most 0.7 seconds for its notes. If they come later, they appear in the open book.
- **To open a book is not to read it.** The place has its own time (`placeAt`), and only a real move changes it. Pages that are set again do not count as a move. A change of form does: the book then goes on in that form on all devices. The first three pages of a book that is new in a browser do not count, because the place of the account can come later than the book.
- **Another type:** pages have other numbers after a change of type. A closed book is then typeset again at its next opening. An open book, or one with notes that were not sent, is typeset at once with the type of the account, and its notes move with their words. The later place stays, also if the types are different.
- **Removed books:** a removal takes both forms of a book from all devices. The time of the decision counts, not the time of its arrival. A removal without a connection is repeated later, with the time of the decision. A device keeps both forms if one of them is open there, or was read or marked after that time. It then sends them to the account again. On all other devices, nothing of the book stays in the browser: work on it that is under way ends first and cannot bring it back.
- **One job at a time** works on a book in a browser (`alone` in `place.js`): its arrival, its opening, another type, another form, news from the account, its removal. So no job writes over the result of another one.
- **The account went back** (a restored backup): each browser sends its books again, also if another device wrote to the old record first. The record names the last write of each browser and id (`writes`). If the write that a browser knows is not there, the account lost it.

Each record has a revision: the time of the write in milliseconds. Thus the server never gives a number twice, not even after a restored backup. The server refuses a record that does not follow the revision it has (409), and sends its own record with the answer. If it has no record of the book, the answer is 404 (`not_found`), and the browser sends the book again with all its notes. Each request names its account, so a tab of another member cannot write.

A book leaves the browser without a removal only if the server says `no_item`. A 404 of an older server, or an empty answer, removes nothing.

`test_reader_sync.mjs` simulates three devices with lost connections and closed tabs. It does so for a PDF, for a text whose type changes, for a book in two forms, and for one that is removed now and then. At the end, all devices must have the same book, and no note may be missing. To try other random stories: `SEEDS=1000-2000 node --test test_reader_sync.mjs`.

## Our look comes first

Folio's interface is not our interface. These rules hold for each version:

- **Styles.** `skin.css` stands in the first layer of the page, and the server adds `!important` to each of its lines. A rule of Folio cannot win, not even with `!important`. The skin states each value that belongs to our look, also if Folio has the same value today.
- **Controls.** `parts.js` lists the controls that we show. A control or a window that is not on the list stays hidden. Its line or section goes with it.
- **Behaviour.** One click opens a book, and Back leads to the page before. Titles, authors and cloth colours come from the library. Import, backup and the catalogue of other libraries are switched off.
- **Places.** `keepOurTray` in `tools.js` keeps the flag in the upper bar and the way back beside the page number. Redo shows only when there is something to undo or redo. A tap on the small tool brings the tray back and keeps the tool. The first tool that a member takes up bobs once, because a long press opens its settings.
- **No function without its controls.** Folio can type notes on a page, change a highlight that is tapped, and keep removed books in a bin. Their controls are hidden, so `boot.js` and `shelf.js` switch the functions off: a tap with the pen makes a dot, a tap on a highlight is a usual tap, and a removed book leaves the account at once.
- **No dictionaries.** Folio asks another site for its list of dictionaries when a member picks up a word. The content policy refuses this, and each refusal is an error on the page. Thus `boot.js` tells Folio that it knows no word (`lexicon.knows`), and Folio does not ask.
- **Folio does not change stored covers.** It wants to look at each stored EPUB again and to replace some covers and cloth colours (`plainCovers`). Covers and colours come from the library, and this work can disturb a book that is typeset again at the same time. Thus `boot.js` switches it off.

**To show a new control of Folio:** add its selector to `parts.js`, give it our look in `skin.css`, and look at it on a computer and a phone, light and dark. If it is a switch, a slider, a choice or a button, make sure that `look.ts` finds it. [UI.md](UI.md) has the design rules.

### The window "i"

The window "i" is about the book, not about the reading. It opens short, and each large part has its own level.

- **The first level** has the cover, the title, what the book is, and four rows at most: *Show in library*, *Cover and binding*, *Paper* and *Type*. A row shows its value, for example the colour of the cloth.
- **A row opens a level.** The title of the window changes, and an arrow beside it leads back to the same place. `deeper.js` makes the levels and `about.js` sorts the parts of the engine into them. No control of the engine is lost.
- If the engine draws the window again while a level is open, the level stays open.
- **The translation and the X-ray are not in this window.** Each has its own sign in the bar. A press switches it, and a right-click or a long press opens its settings (`signs.js`). A new function with settings of its own gets the same two presses.

## The glass of the controls

Folio makes each control and knows its state. The library draws its own glass in it. Thus the function stays Folio's, and the control looks and moves as on the other pages.

| Control | Glass |
| --- | --- |
| Switch, check mark | `Switch` and `Checkbox` of the kit |
| Slider | `RangeSlider` of the kit. The thickness of a pen has a wedge, and a tone has its colours. |
| Choice between words or signs, open button in a bar | One lens. It moves to the choice. |
| Choice between pictures or colours | One ring. It moves to the choice. |
| Bar, button | The clear and the tinted glass of the kit. A bar shows the page that lies behind it. |
| Panel, menu | No glass, as on the other pages. It opens from its button. |

- **The library page lends the glass.** The reader is a different document, and the kit draws only in its own. Thus `vite.config.ts` builds a second copy of the kit (`virtual:lent-glass`). In this copy, each name of the browser (`document`, `matchMedia`) belongs to the window of the reader. React comes from the library page. `boot.js` gets the glass as a function (`host.glass`), so the content policy of the reader needs no exception.
- **`look.ts` finds the controls.** Folio often makes a part of its page again. After each change, `index.tsx` looks again and gives each control its glass.
- **`adopt.tsx` stands in for UI SDK.** The controls of the kit then draw in the element of Folio, and do not make one of their own.
- **`press.ts` keeps one press one change.** The switch of the kit answers when the finger goes up. The browser then sends its own click for the same press, and Folio must not get it. On a slow device this click can come late, so no time limit decides. The click counts as part of the press until the next press begins.
- **`stage.ts` shows the book behind a bar.** The kit cannot see what Folio draws. Thus each bar gets a copy of the picture behind it. When a bar goes away, its copy goes too. If not, the glass next to it shows the old picture.
- **`print.ts` finds print behind a bar.** The glass then covers more, so that its signs stay clear. The stripes at the spine of a book look like letters, but they are narrow. Thus only a wide line counts as print.
- **The plain look stays.** `skin.css` gives each control a look without this glass. Browsers without WebGL 2 use it, and tabs that were open before an update.

In `skin.css`, do not write `transition` for the background, `scale`, `translate` or `touch-action` for an element that has glass. The kit sets them.

The kit draws in a canvas that is larger than the control. `contain: layout` keeps this canvas out of the size of a panel. Without it, a small window shows a scroll bar that it does not need.

## The light of the room

Folio has lamps, a window with sun or rain, a time of day, walls and dark pages. Each of them changes the light in the room. Our glass stands in that room, so the same light falls on it.

**A control has no colours of its own for a lamp.** It has its usual colour, and the light of the room colours it. Never write a second set of colours for a lamp, a weather or a wall. Thus a new lamp of Folio is correct without more work.

**Without a lamp and without weather, nothing is different.** Each factor is 1, `--lit` is 0, and the filter does nothing. The owner approved this look. A change to the light must not change it:

- Compare pictures of the version before and the new version, without a lamp, light and dark. Only a rounding of one or two levels of 255 is correct.
- Take the exact colour of the part that you replace, also for a shadow or an edge.
- A helper that only a lamp needs (a background, a layer) is there only while a lamp is on: `[data-lit]`. A layer that stays below text changes how the browser smooths the letters.

| Part | Task |
| --- | --- |
| `light.js` | Reads the lamps of Folio and calculates the light that falls on white paper. It decides between the light and the dark look (`data-tone`). No other file decides this. |
| `skin.css` | Each colour is a token on `body`: our usual colour, multiplied by the light |
| `colours.ts`, `lit.ts`, `track.ts` | Give these colours to the glass, the knobs and the tracks |
| `library/room.ts`, `ui/reader.css`, `views/reading/reading.css` | The same light for the header and the shelf of the library. The wall of the shelf has the colour that `wallBeside` calculates. |
| `marks.js` | Folio paints the marks of a search and of a selection into its pages. This file changes their colours to ours. |

**For each new part of the reader:**

- **Colour.** Use a token of `skin.css`. If you need a new one, write it on `body`. Add its name to `COLOURS` in `light.js` and to the list of `body[data-turning]`. It then changes together with the others.
- **Factor.** Use `--light-*` for a surface, `--white-*` for a white part, and `--glow-*` for an accent. In the dark look an accent shines, so it takes only half of the light.
- **Clear colours** take the light in their own value. A filter over them also changes what you see through them.
- **Pills, chosen rows and tinted buttons are solid.** The kit reads the colour behind the glass and ignores its alpha.
- **Small pictures** (a cover, a paper, a wall) take the light through the filter `#lamplight`. Add them to the list `body[data-lit] :is(.dot, …)` in `skin.css`. The filter also colours what is inside them, so a ring there has the plain accent.
- **A script reads a colour with `colours.ts`.** A browser can answer with `#…`, `rgb(…)` or `color(…)`.
- **Contrast.** Text has 4.5 or more and an icon has 3 or more, in each light. A lamp makes the inks stronger and a chosen row darker (`--lit`). A track with its own colours gets a thin edge.
- **No transition on a value that a script reads.** The script gets the old value. If the system asks for less motion, Folio gives each element a transition of 10 ms. Thus our skin sets `transition: none`.
- **Windows** grow out of their button and glide to a new size. Add the button to `OPENERS` in `windows.ts`.
- **New names** that only our files use, for example `data-lit`, belong in `OUR_OWN` in `tools/reader_upstream.py`.

**The change between light and dark** takes 0.48 seconds. `body` has `data-turning` during this time, and only then the colours have a transition. `light.js` removes `data-turning` first and tells the glass after that. In the other order, the glass keeps the colours of the look before. A lens starts again after the change, and waits until its window is at rest.

**A page that changes its colour tells the glass.** The kit takes a new picture of the page at most every 120 milliseconds, and does not try again later. If a member left a dark book just after such a picture, the light bar showed the black page behind it and stayed grey. `followThePage` in `ui/glass-start.ts` watches the attributes that change the page (`data-theme`, `data-reading`, `data-away`), and each glass then takes a new picture at once. A new attribute that colours the page belongs in this list.

**Kinds of lamp.** `SHINES` in `light.js` tells how much of a lamp falls on the wall behind the bar: a lamp with a shade, a near one, or a far one. `WINDOWS` tells it for the sun and the rain. Folio's own data gives the kind (`cone`, `far`, `day`).

**The first picture.** The browser keeps the light of the last visit (`library.room@<account>`). The page shows it before Folio draws, so no bright frame appears in a dark room. Folio does not keep a candle, so we do not keep it.

### The light on a notebook

A [notebook](PAPER.md#notebooks) is not a book of Folio. Its pages are usual elements of the page, so that they scroll and zoom quickly. But the light on them comes from the engine of Folio, and it is not a copy:

1. The frame of the reader stays invisible and awake (`lend` in `realm.js`), and shows no book.
2. `desk.js` lays a white plane in the scene of Folio. The lamps, the sun and the rain light it with the same program as the paper of a book.
3. The picture of the plane goes to the canvas `.desk__light`. It lies over the table and the pages with `mix-blend-mode: multiply`. Thus white paper takes the light, and ink stays dark. The light is soft, so 0.4 points for each pixel of the page are enough (`FINE`).
4. The controls (`LightPanel.tsx`) change the settings of Folio's `lighting`, which a book uses too.

Rules:

- **Only the light is in sight, never the lamp.** A book stays in its place, but the pages of a notebook move. A lamp on the table would lie on each page that goes by. So it stands just outside the table (`standOf` in `table.js`), as in a book, where the owner does not see it either. The arrows and the small copy of the page go away while a page moves.
- **The engine draws only when the light changes.** A candle draws 30 frames in a second, and 20 on a phone. By day and by a desk lamp it draws nothing.
- **The hidden reader rests.** While a notebook is open (`app.isElsewhere`), the reader does not colour or measure its own glass. It had done this for each flicker of a candle: a slow phone then showed 6 frames in a second. Its controls are out of the layout too (`body[data-elsewhere]`), because the engine changes the colour of its page while a lamp comes on.
- **The colour of the table is set on the table itself, not as a variable.** A variable goes down to each element, so the browser calculates the style of all pages again. For the same reason `light.js` changes the colours of the buttons in larger steps here (`CALM`).
- **The veil starts and ends without a step** (`shareOf`). By full day it is not there at all.
- **`close` gives everything back:** the size of the picture, `lighting.app` and `lighting.at`. A book that opens next must not see a difference.
- If the engine cannot start, the shelf's simple light stays on the table.

**The checks.** `test_reader_desk.mjs` and the part `notebook` of `tools/reader_check.mjs` check the light on a notebook: each lamp, its side and its colour, dark pages, the day after the last lamp, and a book after the notebook. `test_reader_light.mjs` checks the calculation, and `test_reader_glass.mjs` checks the glass. The parts `lights` and `shelfLights` of `tools/reader_check.mjs` put on the lamps, the weather and the walls, in a book and on the shelf. It looks at the picture on the screen: light or dark, the colour of white, the colours of a slider, the contrast of all signs and words, and the edge below the header. A new lamp goes into `LAMPS` there. `--pictures <folder>` keeps the pictures. Look at them after each change to the light.

## The pen

Folio follows the pen with one simple filter, and treats a mouse as a pen of even weight. `nib.js` and `pen.js` put our own steps in its place. `nib.js` finds out who draws, and with which end. `pen.js` makes the line. They apply to the pen, the pencil and the highlighter. The control **Steadiness** sets how strong the steadying is. At zero, nothing is steadied.

**Each device has its own feel**

| | Stylus, Apple Pencil | Mouse | Finger |
| --- | --- | --- | --- |
| Steadied over | 8 to 20 ms | 40 to 60 ms | 20 to 45 ms |
| Width of the line | Pressure and tilt | Speed: thinner when quick, with fine ends | As the mouse |
| Begins | At once. No tool has to be chosen: the last one is taken | With a tool in hand | With a tool in hand |
| Other end or button | The eraser end and the button on the side erase | The right button erases, with each tool and without one. The wheel button moves a page that is close | |
| Before it touches | The mark shows under the stylus, in its size and colour | Pen, pencil, highlighter and eraser: the pointer is the tool. [Strips have the usual pointer](#the-tool-at-the-pointer) | |

A stylus that reports no real pressure gets the width of the mouse. The highlighter is even for a mouse and a finger. **Pressure** in the settings of a tool also sets how much the speed counts.

A tap with a stylus stays a tap, and a stylus that is held on a word picks it up. A stylus that moves writes, also in the outer margin, where a finger or a mouse would turn the page.

**The right button of a mouse erases** while it is held, and the pointer is the eraser for this time. The tool in hand stays. On the end of a strip, it takes the strip off. It never turns a page and opens no menu of the browser on the book. On a Mac, Ctrl with a click does the same. A quick mouse reports only a few places, so `nib.js` also erases between them (`wipe`).

**How the line is made**

1. **The ink is at the pen, and becomes steady behind it** (`Trail`). A filter that waits for the pen makes the line late, and this feels stiff. So the last point is always the place of the pen. The points behind it become steadier for up to 0.3 seconds, while the next ones arrive. A slow hand trembles, so it is steadied more. The trail counts time and not reports, so a mouse with 125 or 1,000 reports each second feels the same.
2. **The next 14 ms are drawn ahead**, in the direction of the last 32 ms. Without this the line ends behind the pen, because the picture needs time to reach the screen.
3. **The line becomes fair behind the pen** (`Fair` in `fair.js`), and once more in full when the pen is lifted (`settled`). [How it does this](#a-fair-line). Corners and both ends stay where they are. A stroke below 3% of the width of the page does not change.
4. **A clear circle, a clear oval and an almost straight line become even by themselves** (`shapeIn`). The limits are strict: the loop must be closed, larger than a letter and near to the shape. A cloud, an eight, a bracket and writing stay as they are.
5. **Hold the pen still for half a second at the end** and a rough stroke becomes a line, a wave, a circle, an oval, a triangle or a box. While it is held, the pen pulls the shape larger or smaller and turns it. Lines, boxes and ovals that are almost level become level. A busy device can be late with its clock, so the times in the pointer events decide when the pen is lifted. A shape that was held is then made, and a line that moved on while the device was busy stays a line.
6. **With Shift the line is straight**, in steps of 15 degrees.

A line that changes when the pen is lifted goes to its new form in 150 ms, and jumps if the system asks for less motion. The final stroke is stored before that. The next stroke, undo and a page that turns end the change at once.

**Undo** first brings back the stroke as it was drawn, and then removes it.

A shape is stored as a usual stroke with a few points. Thus all devices, the export and an older version of the reader show it. A smoothed line has fewer points than before.

### A fair line

A wave shows each fault of a hand. An average over the neighbours takes the trembling away, but it also makes each crest lower, and a fixed strength is too weak for a large wave and too strong for a small one. The first version found a "corner" at each crest and kept its kinks. `fair.js` does this instead:

- **The bend changes evenly.** The line is a balance between two wishes: stay near the hand, and change the bend as little as possible (the third differences of the points). It is solved twice, so that crests keep 90 to 100% of their height.
- **Each place gets its own strength.** Eight strengths are tried, from 1.2% to 13.5% of the width of the page. Each point takes the strongest one that does not move the line away from the hand by more than a hand trembles. Thus a large wave becomes very smooth, and small letters in the same stroke keep their form.
- **A mouse trembles more than a stylus,** so `TREMBLE` has a limit for each device. Steadiness moves this limit.
- **A corner is a place that a smooth line would cut off** by more than 0.2% of the page, with a sharp turn. The crest of a wave is not one.
- **While you draw,** only the last stretch behind the pen is solved again. What lies further back is final, so the line does not swim. The last point stays at the pen.

Roughness of a wave that a mouse draws slowly (the mean change of the bend; the ideal wave has 13): 50 before, 23 now. While the line is drawn: 102 before, 36 now. In Chrome this adds about 1 ms to each picture, and the time between two pictures stays the same.

**A wave that is held becomes even** (`waveIn` in `shapes.js`): at least three crests, with steps and heights that are almost the same. The crests then have one height and one distance. Without holding, a wave only becomes smooth and stays yours.

**A long stroke must not become slow.** Folio drew the full stroke again for each picture, and Chrome checks the full path at each `closePath`. With 2,700 points one picture took up to 390 ms, and the end of the stroke 350 ms. Three things keep a picture at about 5 ms, and the end at 12 to 60 ms:

- `closePath` does nothing while strokes are drawn. A filled path closes by itself, and all pixels are the same.
- Only the part of the stroke near the pen is drawn again (`lastPart`).
- When the pen is lifted, only the area of the stroke goes to the graphics chip.

`test_reader_pen.mjs` draws many rough shapes and checks which ones are found, how each device feels, and that the ink is at the pen. The Chrome check draws a circle and a box with a mouse, looks at each tool in the bar and at the pointer, and writes and erases with a stylus.

### How the tools look

The tools are real stationery that fits the glass of the bar and the paper of the book. `tools.js` draws them for the bar. The order, the height and the tip that points up come from the tool picker of Apple's PencilKit. The first version copied its white barrels too. The owner refused it: white bodies and white outlines look pasted on glass and on paper.

| Tool | Look | It shows |
| --- | --- | --- |
| Pen | A clear barrel, tinted by its ink, with the ink inside | The colour of the ink. A thicker line has a thicker core |
| Pencil | Cedar wood and lacquer | Graphite is slate. A red or a blue pencil has its own lacquer |
| Highlighter | A clear barrel in its own colour, with a slanted or a round felt tip | The colour. A wider line has a wider felt, a stronger ink a fuller core |
| Sticky strips | Three films in a clear holder | The colour in use is the highest |
| Eraser | A rubber in a lacquer sleeve | |

Rules for a new tool or a change:

- **No white body and no outline.** An edge is a soft, darker line of the same material, inside the shape (`rim`). White is only a gleam along the barrel (`gleam`). A test checks this.
- **No signs on a tool.** Colour, core and felt show the settings.
- The tool in hand stands 12 px higher and stays inside the bar. All tools fade a little at the foot, into the glass.
- Look at a tool in the pixels that the screen gets, at 100% and 150%, on light and on dark pages. A large picture hides a hard edge.

### The tool at the pointer

A drawing in the style of the bar is too coarse at the pointer. There the tools are small photographs of real objects: `hand.webp`, made with a path tracer. `hand.js` puts them on the page, and `nib.js` decides what the pointer shows.

- **The pointer is only a pointer.** It shows the tool, and it shows no preview of what the tool will make: no bar under a highlighter and no strip. The strip tool has the usual pointer of the system, and a highlighter gets it when the mouse rests. The owner asked for this on 2 January 2027.
- **Do not disturb the reading.** This rule is above all others. The tools are slim, 46 px at most, with a faint shadow, and the words below stay readable. When the mouse rests for 1.4 seconds, the tool goes away and only the mark of a pen or the ring of the eraser stays. It comes back with the first movement.
- **True measures.** All tools have the same scale: a pen of 140 x 10 mm, a pencil of 120 x 7 mm, a highlighter of 133 x 12 mm, an eraser of 43 x 18 mm. They stand at 38 degrees to the page.
- **The mark is exact.** The tip is the place of the ink. Below it is the mark in its true size and colour: a dot, or the ring of the eraser. On a dark page the mark of a dark ink is light.
- **No outline.** The light, the material and the shadow give the form.
- A stylus is a pen itself. Under it there is only the mark, as Apple recommends for a hovering Pencil.

`tools/draw_pointer.py` makes `hand.webp`. It needs Python 3.13 with `bpy` (Blender as a module), `numpy` and `pillow`, which are no part of the project, and a graphics card from NVIDIA. It takes 30 seconds. The order of its pictures is the order in `hand.js`. A colour that has no picture gets the first one of its kind, so add a new colour of Folio to both files.

Browsers refuse a pointer larger than 128 px. Near the edge of the window, Chrome shows a cross in place of a pointer larger than 32 px.

`skin.css` is served with `!important` on each line. Thus a style on an element has no effect, and the pictures come as variables: `--look` for a tool, `--mark` for the mark under a stylus.

## Sticky strips

A strip of see-through film marks a line or a paragraph, and its end stands out of the book. Thus a member sees the marked places also when other pages are open. It is the tool next to the highlighters in the bar.

| The member | The strip |
| --- | --- |
| Taps a line, **Short** is chosen | A tab in the margin beside the line. No word is covered. |
| Taps a line, **Long** is chosen | Film over the full line and out of the page |
| Drags over words or lines | Film over these words. The first line gets the tab. If the words end before the line does, the tab stands alone in the margin. |
| Taps a strip with the tool | **Remove** appears above it. |
| Taps the end of a strip | On the open page: **Remove**. On another page: its words and its page, and a second tap goes there. |
| Taps **Remove** | The strip comes off. Undo brings it back. The eraser and the right button of a mouse also take a strip off. |

The label closes with a second tap on the strip, a tap elsewhere, Escape, a new mark, a turned page, or after 6 seconds. One tap never removes a strip.

- **A strip is a mark like all others.** It is a stroke in the marks of its page (`tool: 'strip'` or `'tab'`) with the words below it. Thus the account, two devices, undo, the list of notes, new editions and a change of type treat it like a highlighter. The server and the tables did not change. A tab of the browser with older code shows it as highlighter.
- **Lines of one paragraph are one strip.** Neighbouring lines with the same colour have one tab (`runsOf` in `film.js`). A strip that is laid twice on the same words is one strip, and both go together.
- **A strip has one size.** It is 5 mm high and stands 12 mm out of the page, as if it came from a pad. It does not grow with the letters: on a large title it lies where you tapped. Only in very small print it is less high, so that it does not cover the next line.
- **Vertical lines** get the film down the column, and the tab stands at the height where the passage begins. Tabs at the same height stand one below the other.
- **A short strip holds on to the first word of its line,** so it stays one piece if the type changes. Its name in the list is the full line.
- **A page without words** (a scan) takes strips too, at the height of the pointer.
- **The six colours** are the colours of the highlighter.

### The sheet of film

The first strips were two things: ink on the page, and a glossy sheet outside. The seam between them, their two kinds of light and their thick edge looked false. Now a strip is **one sheet** from the first word to its tip (`sheets.js`). It follows the page, also while the page turns, and leaves it at the edge with a small curl. Each strip curls and turns a little differently, always in the same way (`chanceOf`).

| Layer | What it does |
| --- | --- |
| Shadow | Soft, on the block and on the table, below the free end only. Near the page it is narrow and dark, at the tip wide and pale. A page that stands in the air casts none. |
| Dye | Multiplies what lies below it, as a clear film does. Print stays black. |
| Film | The plastic in the light of the room, with each lamp. Thin over the words, and more solid where several layers of glue and colour lie outside the page. On dark paper it is stronger and the dye weaker, so that the print stays clear. |

- **No thickness is drawn.** Real film has 0.05 mm. The edge is a fine darker line.
- **Two piles for the whole book:** the strips of closed pages, and those of open or turning pages. Each pile is three draws, and is made again only if something in it changed. 300 strips: 0.008 ms for each picture at rest, 0.6 ms while a page turns (2.6 ms before).
- **Strips are not in the picture of the marks.** A page with strips and no other marks needs no such picture, which saves up to 35 MB for each page.
- `sheets.js` changes one line in the shader of Folio's `makeSkin` so that the film can be thin and solid in one sheet. If a new Folio has a different line there, the film has one density, and nothing breaks.

`test_reader_strips.mjs` checks the places. The Chrome check puts strips on a line and on a paragraph, takes them off and brings them back.

## On a phone

An upright phone shows one page at a time. Folio fits the paper on the screen, and the margins leave letters of about 9 pixels. `frame.js` fits the print instead: about 12 to 13 pixels, and the full page is still on the screen. Nothing is typeset again, so page numbers and notes stay the same on all devices.

- **One frame for the book.** The frame comes from the positions of the words on 20 pages, evenly over the book. Left and right pages have mirrored frames. Thus the view does not move from page to page. The browser keeps the frame, so the next opening knows it at once.
- **Print is never cut.** A page with a wider table or picture shows all of it. The next page has the usual view again. Page numbers, running heads and footnotes are print.
- **The paper is one step away.** Pinch out a little to see the whole paper with the notes in its margins, and further for both pages. Two taps go back to the print.
- **A scan without words shows the paper.** So do wide screens, and tablets, whose letters are large enough.

### A look at the edges

With one page on the screen, the strips and the ribbons are beside it. `glance.js` tells from the movement of the finger what the member wants:

| Movement | Result |
| --- | --- |
| Quick swipe to the side | The page turns, as before |
| Slow drag to the side, or a drag after a rest | The view goes with the finger to the edge of the book. There the ends of all strips stand out of the block, and the wall of the room shows. |
| Drag down or up | The head of the book with the ribbons, or its foot |
| Slow drag that goes on past the edge, over almost half of the screen | The page lifts and turns with the finger |
| Finger on the outer rim of the page (8% of its width) | The page lifts at once |

- **The limit is 0.35 px/ms** at the moment when the finger has moved 8 px. A finger that rested for 0.26 s first always looks. A swipe of a page is three times as quick.
- **The times of the touches decide, not the clock of the page.** Folio picks up a word when a finger rests on it for 0.42 s. On a busy phone, this timer can end before the page gets the movements of the finger. If a movement started before the 0.42 s, `glance.js` lets go of the word, and the movement counts.
- **Folio lifts the page in the outer 22%** of its width. A thumb starts there, so on one page `glance.js` leaves only the rim for this.
- **The view stays at the edge** if the finger goes 40% of the way. A tap on a strip or a ribbon works there as on a computer. A tap beside it, or a quick swipe back, leads to the page.
- **After the first strips on a phone, the view shows the edge once** for 1.2 seconds, when the member puts the tool away. Thus they learn where the ends are.
- With a tool in hand, close to the text, or with both pages on the screen, the finger does what it did before.

`test_reader_glance.mjs` checks the movements. The Chrome check does them with real touches on a phone.

### The strips at the edge

An upright phone has no room beside the page, so the ends of the strips were off the screen. `fringe.js` shows them as small tabs at the edges of the screen: the strips of earlier pages on the left, of later pages on the right. The strips of the open page stand at their lines.

| Movement | Result |
| --- | --- |
| Tap on a tab | The book opens at its page. A tab of the open page offers **Remove** |
| Finger that stays on a tab, or slides along the edge | The label shows the words and the page of each strip below the finger. Let go to open it |
| Swipe to the side that begins on a tab | The page turns |

- A tab is small, but its field for the finger is up to 30 px wide. Tabs beside each other keep a small gap. With very many strips they lie closer, like the pages of a fan, and sliding still finds each one.
- The tabs go away with a tool in hand, close to the text, and while the edge of the book is in view.

`test_reader_fringe.mjs` checks the places. The Chrome check goes back to a strip with a tap at the edge.

### A screen that turns

Folio moves the book to its new size and place slowly, and asks for the pages again at each size. A phone can report more than one size while it turns.

- **The book is at rest at once.** `rotate.js` puts the view and the book in their new place before the next picture.
- **The pages are asked for once,** 0.25 seconds after the last size. The pages that are there stay in sight.
- **Close to the text,** the same words stay in the middle, in the same size.
- **The edges come first.** The room for the camera and the home bar is read before the book is measured, on all four sides. It is read again after 0.25 seconds.

`test_reader_rotate.mjs` checks this. The Chrome check turns a phone on its side and back.

### A slow phone or tablet

- **A page that moves can have fewer pixels.** If more than half of the last pictures took more than 25 ms, `pace.js` draws a moving page with 0.7 of the usual sharpness, thus half of the pixels. A page at rest is always sharp. A page is also sharp while a tool is in the hand. The next book starts with full sharpness.
- **The glass copies the book only when it looks at it.** `stage.ts` made a copy for each bar and each picture, but the glass looks at most every 150 ms. It now copies at that rate, one time at the end of a movement, and at once when the screen turns.

### Full screen

- **A phone opens a book in full screen,** if its browser can do this (Android). Back leaves both. The button at the right end of the bar leaves full screen and goes back to it, also on a computer. The browser remembers the choice (`library.full`).
- **An iPhone has no full screen for web pages.** There the button does not show. A member who puts the library on the Home Screen gets it without the bars of Safari (`mobile-web-app-capable` in `babel/frontend/index.html`).
- **The display stays on** for 4 minutes after each touch while a book is open.

## The first drawing

On Windows, a browser that has not seen Folio before needs some seconds to compile its graphics programs. The page cannot answer during that time if Folio draws too early. Thus `graphics.js` runs the first pass as "compile, do not draw" and waits in the background. `realm.js` holds Folio's frames until then.

The floor and the wall of Folio's own shelf use one program that Windows compiles again at its first use (1.4 seconds). A book does not show them, so it does not wait for them.

## Security

- The files come from one commit. The checksum covers all of them. A file that does not match is not installed.
- The content policy of the reader lets it talk to the library only. It cannot send a book to another server. Folio's catalogue of other libraries is thus switched off.
- Members only: without a session, `/reader/` answers 401.
- An EPUB becomes typeset pages or a PDF. Its scripts do not run, not in the browser and not on the server.
- On the server, the pages of an EPUB are drawn, and the code of Folio runs, only in a [closed Chrome](SECURITY.md#original-pages-in-the-library-of-babel).

## Newer versions of Folio

The [fixing agent](AUTO_SYNC.md#pull-requests-that-repair-themselves) brings them. Nobody has to do anything.

1. It looks at Folio four times a day. A version must have rested for a day, because Folio often corrects a version within hours. If Folio changes each day for a week, the newest version that is one day old comes.
2. It downloads the version and compares each file with the commit.
3. It compares the code with the version in use, and refuses code that wants more than a reader needs: the page around the reader, cookies, the library's own addresses, other connections, text that runs as code. A bundled library must be an official release (npm). Other licence terms also stop a version.
4. It opens a pull request that changes `COMMIT` and `CONTENT` in `babel/reader_engine.py`, and nothing else. The text lists what is new in Folio, which new controls stay hidden, and which names our files use that Folio no longer has.
5. CI reads made-up books in Chrome with the new version, among them a PDF, an EPUB, a text, a large scan, and an EPUB with formulas that needs its original pages. One click must open them, the place and a highlight must reach the account and a second browser, and our look must stand.
6. If CI passes, the pull request merges and [goes live](GOING_LIVE.md). The files are on the server before that, so members do not wait. The version before stays there for 14 days.

| If | Then |
| --- | --- |
| CI fails | The fixing agent repairs our files, up to three times. It can read both versions of Folio in its clone. |
| The repair does not help | The pull request is closed. The reader stays on its version until Folio has a newer one. |
| A version is refused | The reader stays on its version. An issue with the label `needs-owner` gives the reason. |
| Nothing came for 30 days although Folio is newer | One notice |

**What a newer version can break:**

| Folio changes | Then | Found by |
| --- | --- | --- |
| A name that our files use: an export, a method, an element or a file | A part of the reader does not work | `missing` in `tools/reader_upstream.py`. `reader_check.py` stops with the list of names |
| `readEpub` or `setScenes`, or what they return | The server cannot compare a book with its text, and prints each new EPUB file | "the engine shows which EPUB needs its original pages": the plain EPUB must stay a text |
| How it measures the view or reads the words of a page (`measureView`, `setRest`, `pagePx`, `text.words`, `readPage`) | Small letters or cut print on a phone, or a change of form that loses the place | "the print of a PDF fills an upright phone" and the same for the EPUB and the original pages. "the control for the type changes to the original pages, at the same words" |
| How it lays a book down and opens it again (`hold`, `reopen`, `finishClose`), or its window for the type | No change of form | The same check of the control. "a mark stays with the form in which it was made" |
| How it sets a page (the methods of `Book` in `js/type/compose.js`) or names it (`Numbers` in `js/text.js`) | Books without their printed numbers, or books that do not open | "a book with the page numbers of its print uses them" |
| How it lists the books of the shelf (`listBooks`, `metas`) | A book with two forms is there twice | "the shelf shows such a book once" |
| How a page arrives (`showPage`): a canvas, or plain pixels from a worker | A page stays empty on a phone | "a page that a worker painted comes as plain pixels" in `test_reader_frame.mjs` |
| How it hires its painter (`hire`, `ask` and `leave` in `js/painter.js`), or what its worker loads (`js/painter-worker.js`) | Large scans are painted on the main thread again, and pages turn less smoothly | "a large scan opens with a painter in the background" |
| How it removes books (`putAside`) | A removed book comes back | `test_reader_shelf.mjs` |
| Its styles | Another look | The checks of our look. One of them adds styles that insist |
| How it keeps its lamps, walls and dark pages (`lighting`, `roomLight`, `palette`, `DAY`), or how it draws (`draw`, `canvas`) | Our glass has the wrong light, or is light in a dark room | "our glass takes the light", for each lamp, weather and wall |
| The colours of its marks on the pages (`js/ink.js`) | The marks of a search are not ours. Change the first column in `marks.js` | "the marks of a search have our colours" |
| A switch, a slider, a choice or a bar: its element, its `role` or its state (`aria-…`) | The control has only the plain look, or the lens is at the wrong place | "the bars are our glass", "the lens stands on the choice", "the switches and sliders are our glass, and work" |

**Rules for a repair:**

- Change our files only. Never copy a file or a part of Folio into the repository.
- Keep our look and our way to use the reader. Do not remove a line of `skin.css`, a control of `parts.js` or a check to make a version pass. If Folio gave a control another name, use the new name.
- If Folio changed what our modules use (`folio.reader`, `folio.shelf`, `folio.ui`, the exports of `js/store.js`, `js/leaves.js` and `js/type/epub.js`), change our module.
- If a control lost its glass, change the selectors in `babel/frontend/src/reader-glass/look.ts`. A name that only our glass uses belongs in `OUR_OWN` in `tools/reader_upstream.py`.

**By hand:** `python tools/issues.py engine` takes the newest version now, without the waiting time. After an agent read the reason and found it harmless, `python tools/issues.py engine --accept <commit>` takes a refused version. To stop a version, convert its pull request to a draft. While the draft is open, no other version comes.

The version is in the address, so browsers take the new files at once. An open tab can finish with the old page if the commit is the same. After a new commit, it must load the page again.

**A page that stalls.** Each command to Chrome has 120 seconds for its answer (`reader_answers.mjs`). If a page does not answer, or does not draw any more after a failed wait, the check names the page's last command and the run stops. The checks after it would only wait for the same page. CI then starts all checks of the job again, once, with a new Chrome. A plain failure does not stop the run. `test_reader_answers.mjs` checks this.

**Limit of the check.** It finds code that asks for too much in plain words. It cannot find code that hides this with care. The reader runs on the address of the library, so such code could act as the member who reads. The day of waiting and the refusal of unreadable code make this less probable. A separate address for the reader would exclude it.

## Limits

- MOBI, AZW, AZW3, FB2 and DjVu files open after they [became an EPUB or a PDF](../babel/README.md#books-in-other-forms). Until then, **Read** shows a wheel.
- Original pages have the type of their publisher. The "Aa" window cannot make it larger.
- The server looks at each EPUB file once. A newer Folio or another limit does not change the answer for a file that it knows. A member can still change the form of the book.
- The reader needs WebGL 2 and import maps (Chrome, Edge and Firefox of 2023 or later, Safari 16.4 or later). Other browsers keep the old behaviour.
- If a newer Folio sets texts in another way, marks in a text that was set by the old version can be in the wrong place on a second device.
- Two tabs of one browser with the same book are two devices for the account.
- A note that was erased can come back if the account was set back to a backup, or if the book got another type on another device at the same time.
