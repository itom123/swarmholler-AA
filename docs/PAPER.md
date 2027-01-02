# Paper notes

The owner of the library can search the notes of a reMarkable tablet: typed text, highlights and handwriting. All notes are private. The owner can share one page at a time with the members of the library.

The program [babel-paper](https://github.com/itom123/babel-paper) reads the tablet and writes a private index on the same computer. The library only reads this file.

## Who sees what

| Person | Sees |
| --- | --- |
| The owner: the account that `admin_cli.py` made first | All notes, and pages with handwriting that possibly has the word |
| Other members with access to the library, also administrators | Only shared pages |
| Visitors, suspended accounts, accounts without access to the library | Nothing: `401` |

The server takes the person from the session. A request cannot name an account. The header `X-Library-Account` can only refuse a request: if a different person is signed in now, the answer is `403`.

If the owner loses the access to the library, the shared pages are closed for all.

## Switch it on

Without the setting, the feature is off and the server opens no file.

`BABEL_PAPER_INDEX` is the full path of the index, for example `<private folder>\notes.sqlite3`. There are two places for it. The service reads them one time, at its start:

- **`babel/.env` in the data folder.** This is the better place, because only this library reads the file.
- **A variable of the Windows user.** `tools/launch_service.py` passes it on. If both are there, this one is used. All programs of this Windows user get it, also a second library for tests.

Two rules protect the notes from a second library:

1. Only a started service reads the setting. A test that loads the code does not get the notes.
2. The index must have at least one document that this library knows from the tablet (table `remarkable_documents`). If not, the answer is `503`. For a trial with a made-up index, put the id of one of its documents into this table.

Keep the index on a local disk, outside each Git checkout and each folder that is synchronised.

## In the main search

The search page has a Notes section after the local library. It asks the same route as the Notes page, so the same rules decide who sees what. It shows five pages of notes, and pages with possible handwriting in a group of their own. A person can switch the section off, like the others. Without the setting it is not there.

## In the reader

A PDF shows the notes of the tablet on its pages: handwriting, highlighter and marked words, in their colours. The button with the small tablet switches them on and off, and the browser remembers it. They are a layer of their own. The reader paints them below the marks of the member and never stores them with these marks, so an eraser, undo, the account and a download do not touch them.

- **Only the owner gets the layer,** also for a public book and for a shared page. For all others, and without the setting, the answer is that there are no pages (`enabled` is `false`), whatever the book is. The reader then does not ask again.
- **Only exactly the same file** has a layer. The SHA-256 decides, as for a [link](#links-to-books). An EPUB has its notes [at its words](#in-an-epub).
- **One exception:** the library itself [cut the double pages](../babel/README.md#two-page-sheets) of this file or added words to it. [More](#files-that-were-cut).
- **New notes appear by themselves.** An open book asks once a minute and gets only the pages that changed.
- The search in the book also finds the words of the tablet, and pages with possible handwriting. The list of notes has them too.

**Colours.** `lightOf` in `babel/reader/lights.js` (with an equal copy in `babel/frontend/src/library/`, because the release builds the page from its own folder) is the one rule for all highlighters, words and strokes, in a PDF, in an EPUB and in a notebook:

- A named colour has our light version of it (`LIGHT`).
- **On dark pages a highlight glows** in its own colour, below light print. In a book Folio does this. In a notebook `glowOf` in `library/ink.ts` uses the same rule.
- **Grey and black highlighters are one soft grey, and so is each colour without a hue.** The print below stays easy to read, as on the tablet. The owner asked for this on 29 December 2026: they had been so dark that the words were lost.
- Another colour keeps its value. A see-through paint covers as much as on the tablet.

The reader draws the notes at each opening, so a change of this rule reaches all notes, also old ones.

### Files that were cut

The library can show the notes of an earlier file on a file that it cut. The two halves have the coordinates of the sheet, so each half gets its own part (`babel/paper_sheets.py`). Three things are necessary: the original in `data/uncut-originals/<sha256>.pdf`, equal page sizes, and sheets that are not turned. If one is missing, there is no layer.

This layer is from 29 December 2026, when the library still cut such files. Since 2 January 2027 it does [not cut them](../babel/README.md#a-file-with-notes-stays): the owner does not permit the exchange of a file with notes. The layer stays for older cuts, and for an original that comes to the tablet after the cut.

Measured on 2 January 2027, numbers only. A page whose notes were erased does not count:

| Files on the tablet that were cut | Files | With notes | Pages with notes | Pages that show them |
| --- | --- | --- | --- | --- |
| By `cut_lane.py` | 5 | 2 | 27 | 27 |
| By hand, on 26 December 2026 | 57 | 8 | 149 | 0 |

The cut by hand also trimmed the margins, so the pages have other sizes. For one of the 8 files (2 pages with notes) the sizes agree, but its original is in a different folder. All originals are kept, and the notes are still on the tablet and in the [search](#in-the-main-search).

### In an EPUB

The tablet and the reader set an EPUB on different pages. Thus the notes go to the **words**, not to a page. They stand there in each type and size, and also on the [original pages](READER.md#two-forms-of-a-book). The file and its typesetting do not change.

| On the tablet | In the reader |
| --- | --- |
| Highlight | The same words, in the same colour, below the print. It can go over a line, a page, and the notes at the foot |
| Line under words, ring around words | The same stroke at the same letters |
| Line beside a paragraph | Beside the same sentences |
| Handwriting | In the outer margin beside its sentence, as large as on the tablet if there is room, and smaller if not. A tap shows it large on a slip, and the next tap takes the slip away |

- **Nothing new to learn.** It is the same button, the same search and the same list of notes as in a PDF. There is no sign on the page that tells about the tablet: the ink stands where a reader would write it.
- **Small notes never lie on the print, on each other or on a printed page number** (`layInMargin` in `babel/reader/tied.js`). The margin is measured from the text of the page, not from a large title. Checked on 29 December 2026 in Chrome with the eight real books that have the most notes, numbers only: 641 highlights lie on their words, and 579 pieces of handwriting touch neither print nor each other.
- **If the words are not found,** the words around them lead to the place. A highlight then is a line in the margin with its colour, not a guess on other words.
- A phrase that occurs more than one time gets its place from the 80 letters before and after it, and then from the order of the notes.
- The reader matches the words in the browser (`locateAll`), because each type and each device has its own pages. The longest real book with 497 notes takes 1.3 seconds, one time for each opening.
- `page` in the answer of `/paper/layer` is the page of the tablet for an EPUB. Only the reader knows its own page.
- Ink needs the pages that the tablet made from the EPUB. They come [over Wi-Fi](TABLET.md#what-the-tablet-sends) with new ink. Until then only the highlights show.

`layers.sqlite3` beside the index has the drawn pages. babel-paper writes it, and the library only reads it. Without this file there is no layer, and all other parts operate as before.

The place on the page follows from measurements: the tablet has 227 units for an inch, 0 is the middle of the page, and the top is the top. A page of an older version is made to fit 1404 x 1872 instead, from the upper left corner. Ink follows the page as it shows. Marked words of a cropped PDF follow either the page as it shows or the origin of the PDF, because the tablet did both. Each mark knows its own words, so the reader compares the letters at both places and takes the better one (`placed` in `babel/reader/tablet.js`). Without a text layer it takes the page as it shows. This was measured with the letters below each line of 4,797 real highlights: all lines lie on their words. A highlight is drawn as the tablet draws it: straight ends, one even colour also where two lines meet, and below the ink (`layUnder`).

## Notebooks

The Notes page shows the notebooks of the tablet, and the owner can look through them. It is for looking only. Pages that were put into a PDF on the tablet are there too, under the title of the PDF. **Only the owner sees them,** also when a page is shared.

- **Before a search,** the page shows the notebooks as notebooks seen from straight above, with the last changed one first. The sheets below the first page say how thick one is: none, one, two or three (`STACKS` in `Notebooks.tsx`). The covers have no tilt: a turned layer has rough edges and soft ink on a phone. The first page is drawn in the exact pixels of the screen. A search takes their place.
- **The table.** A notebook opens into all its pages, side by side. They have one width and hang down from one line in their own length, so a page is known by its shape. A page of more than 2.4 screens is folded at its end (`FOLD_AT`), so that it does not push the others away.
- **Reading.** A click brings one page near. **Down moves in the page, and sideways goes to the next page.** Thus a change of page is the same move for each length. Each page keeps its place. A small copy of a long page stands beside it: a click or a pull on it goes to that part. Where there is no room beside the page, as on a phone, it lies on the edge while the page moves, and then goes away.
- **Pictures** that were put on a page on the tablet lie below highlighters and ink, in their place and size. On dark pages a photo keeps its colours, a little dimmer. A sign without a ground, such as the calendar of a meeting, turns light like ink. If the file has not arrived yet, a grey field keeps its place.
- **Zoom.** Two fingers, or two quick taps, make a page larger at that spot. With a mouse it is a double click or Ctrl and the wheel. The ink is drawn again at each size, so it stays sharp. A swipe at the edge of a large page still goes to the next page, and the next page has its normal size.
- **Keys.** The arrows, Page Up, Page Down, Home and End move. Plus, minus and 0 zoom. Escape goes back one step.
- **A found word leads to its page.** A hit in a notebook opens the real page, not only its text.
- **The notebooks follow the tablet.** What changes, moves or is deleted there does the same here. An open notebook looks for changes each minute and when the window comes back to the front. If the open page has new ink, it shows it; if it was deleted, the page at its place comes instead. Books are different: they stay.
- The address of a page is `/notes/<document>/<page>`. Back in the browser goes from the page to the table and then to the notes.
- **The light is the light of the reader,** with the same lamps, but only their light is in sight. The button with the lamp has all of its controls: brightness, warmth, flicker, the time of day, the minutes of a candle, the side of the lamp, the wall and dark pages. A lamp that is on in a book is also on here, and the other way round. [How it works](READER.md#the-light-on-a-notebook).

**How it stays quick.** The table uses a light drawing of each page that babel-paper made (about a third of the ink data), 24 pages in one request. Only the page that is near gets its full ink, in parts of 720 px. Measured on 30 December 2026 with the real notebooks, numbers only: all 376 pages are drawn, the 71 pages of the largest notebook in 0.4 seconds, and the longest page (19 screens) moves without a lost frame. On a phone that is six times slower than this computer, the three heaviest pages (up to 118,000 points of ink) move with 60 frames in a second. The table rests while a page lies over it.

**Typed text** is drawn in rows that babel-paper laid out as the tablet does, because the ink beside it hangs from these rows. Our type is not the type of the tablet, so each row is made exactly as wide as there. The breaks of the rows, the sizes, the digits and the marks of lists follow the tablet (see NOTES.md in babel-paper). A see-through copy of the words lies on top, so they can be selected and read aloud.

These pages come from table `sheets` in `layers.sqlite3`. The pictures come from table `pictures`. If the file is of an older babel-paper, there are no notebooks and the search works as before.

## Parts

| Part | Task |
| --- | --- |
| `babel/paper_index.py` | Opens the index with `mode=ro`, finds words, and gives the pages |
| `babel/paper_sheets.py` | Finds the pages of a cut file in its original |
| `babel/frontend/src/views/notebook/`, `library/ink.ts` | The table, the reading of a page, and the drawing of ink |
| `babel/frontend/src/ui/LightPanel.tsx`, `babel/reader/desk.js`, `table.js` | The controls of the light, and [the light itself](READER.md#the-light-on-a-notebook) |
| `babel/paper_words.py` | Folds words exactly as babel-paper does. `FOLDING` must be equal in both |
| `babel/paper_api.py` | The routes, the rules for access, and the shares |
| Table `paper_shares` | One row for each shared page |

No code comes from babel-paper at run time. If the index has a different version, the answer is `503`.

## Routes

All routes are `POST` in `/api/v2`, with the CSRF token and `X-Library-Account`. The words are in the body, never in the address. A body with an unknown field gives `400`. No answer is stored on the way (`no-store`).

| Route | Body | Answer |
| --- | --- | --- |
| `/paper/search` | `q` (1 to 160 characters), `offset`, `limit` (1 to 50) | `enabled`, `total`, `hits`, `possibleInk` |
| `/paper/page` | `revision` | `revision`, `hits`, `shared`, `owner`, `digest`, `unread` |
| `/paper/share` | `revision`, `shared`, and `digest` to share | `revision`, `shared` |
| `/paper/notebooks` | nothing | `notebooks`, each with its first page |
| `/paper/notebook` | `id` | `title` and `pages`, each with its size |
| `/paper/sheets` | `revisions` (1 to 24), or 1 to 2 with `whole` | `sheets`: the light or the full drawing of each page |
| `/paper/picture` | `revision`, `name` | `type` and `data`: one picture of a page, as PNG or JPEG in base64. Only for the owner |
| `/paper/layer` | `book`, and `pages` (1 to 8) or `q` | `pages` with a sign for each version, or `layers`, or `found` |

A hit has these fields:

| Field | Meaning |
| --- | --- |
| `id`, `revision` | The piece of text, and the version of its page |
| `kind`, `origin` | `typed`, `highlight` or `ink`. For ink, `origin` is `person` or `machine` |
| `title`, `page`, `format` | The document, the page on the tablet, and `pdf`, `epub` or `notebook` |
| `sourcePage` | The page of the PDF, from 1. It is empty for an EPUB, a notebook and an inserted page |
| `text`, `snippet` | The complete text, and a short part around the word. Both are plain text |
| `owner`, `ownerName` | If the signed-in person owns it. The name only if the owner shows it |
| `shared` | Members see this piece now |
| `itemId` | [The same book in the library](#links-to-books) |
| `notebook` | The document, if its page can be opened as a [notebook](#notebooks). Only for the owner |

- The hits of one page are together.
- `possibleInk` has pages where a program guesses the word in the handwriting. It never has the guess, and `total` does not count these pages. Only the owner gets them, only with `offset` 0, and 50 at most.
- `unread` tells the owner that the page has handwriting without confirmed text. Other members always get 0.
- For a page that is not there and for a page that is not shared, a member gets the same `404`.
- `beta` in `client-state` has `paper` for the owner. Other members have it only while a page is shared.

## Shared pages

**The owner shares exactly the text that the owner saw.** `/paper/page` gives a `digest` of this text, and `/paper/share` needs it. If the text is different now, the answer is `409`, and nothing is shared.

**A share contains** the title, typed text, highlights, and handwriting that a person confirmed. **It never contains** text that only a program read, and it does not say that there is more.

`digest` is empty if the page cannot be shared: it has no confirmed text, the index could read only a part of it, or there is a newer version that cannot be read yet.

**A share ends** if one of these things is different:

- the page: an edit, or a newer version that cannot be read
- the confirmed text, the title, or the page of the PDF
- the place: the page is removed, or the document is in the bin or missing

The library compares all shares at each request for notes, before it answers. A share that ended does not come back by itself. The audit log has an entry for each share and each end.

The page number is the number at the time of the share. Thus it does not tell that the owner added pages before it.

The owner can always stop a share, also when the index is off or cannot be read. When the index cannot be read, nobody sees a page, and the shares stay for later.

## Links to books

A hit of the owner has a link to a book only if all these points are true:

- The document is a PDF, and the page of the PDF is known.
- `identity.sqlite3` in the folder of the index has the SHA-256 of this PDF. babel-paper writes it. It has no entry for a PDF that was replaced.
- Exactly one book of the owner has a PDF with the same SHA-256 today. Books of other members do not count, also public ones. A book that the library changed, for example a [cut one](../babel/README.md#two-page-sheets), has a different one.

In all other cases there is no link. An EPUB never has one here, because the tablet sets its own pages. Its notes stand in the book itself. Other members never get one.

## What the library keeps

`paper_shares` has the version of the page, the owner, the digest, the page number and the time. It has no title and no text. The text comes from the index at each request, and only if it still has the same digest. Thus the backups and the database studio have no text of a note.

The log has the kind of an error and its place in the code. It has no words of a request, no note and no path.

The search of a member reads only the shared pages. The order and the number of hits do not depend on private notes.

## Check the index

This command opens the index for reading and prints only numbers:

```powershell
$env:BABEL_PAPER_INDEX = '<private folder>\notes.sqlite3'
.venv\Scripts\python.exe -B babel\paper_index.py
```

`searches_that_agree` must be equal to `searches`. If not, the words of the index are folded in a different way.

## If something is wrong

| Answer | Cause |
| --- | --- |
| `enabled` is `false`, or `503` with `disabled` | The setting is not there. Start the service again after you set it |
| `503` with `unavailable` | The index is not there, busy, damaged, of another version or of another library. The logger `paper` in `babel/logs/` names the kind |
| `409` with `changed` | The page is different now, or it is not on the tablet |

## Limits

- Traditional and simplified characters are different characters.
- The search does not look in titles.
- The library sees a change only after babel-paper reads the tablet again. Until then, a shared page stays open.
- The index is not encrypted. Windows protects the file.

## Tests

```powershell
.venv\Scripts\python.exe -B -m unittest test_babel_paper
```

All notes, books and accounts in the tests are made up. The tests need no babel-paper: they have a copy of the tables that the library reads.
