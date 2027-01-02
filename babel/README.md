# The Library of Babel — implemented service

This folder is the working implementation built from `../incognito-design-handover-20261221/final/` and the operator's answers in that folder's `open-decisions-answers.md`.

## What runs

| Unit | File | Windows task | Local address |
|---|---|---|---|
| Library app + API | `server.py` | `Babel Library Service` | `http://127.0.0.1:8750` |
| Enrichment worker | `worker.py` | `Babel Enrichment Worker` | outbound only |
| Mail connector | `mail_connector.py` | `Babel Mail Connector` | outbound only |

All three tasks are headless (since 2026-12-21): they run `.venv\Scripts\pythonw.exe` (no console window, output goes to `babel/logs/`), have no execution time limit, and carry a 2-minute watchdog trigger that restarts a dead unit (a live one is left alone). Re-create them with `ops\windows\install-babel-tasks.ps1 -Interactive`; without `-Interactive` (needs an elevated PowerShell) they run as S4U in session 0 and survive log-off too. Never start these from a cmd window: closing it kills the service.

Public URL: **https://library.a-v-a-n-t-g-a-r-d-e.com/** — Cloudflare Tunnel → `http://127.0.0.1:8750` directly. The old shared-password Basic Auth prompt is no longer in the public path.

The old loopback service on `8743` is retained only as the legacy catalogue/download upstream. The new app proxies its read-only catalogue and transfer APIs for approved signed-in members.

## Operator entry

- Admin username: `librarian`
- One-time generated password: stored only in `data/ADMIN-CREDENTIALS.txt` (NTFS restricted to the current Windows user).
- Sign in at `https://library.a-v-a-n-t-g-a-r-d-e.com/login`.
- Admin console: `https://library.a-v-a-n-t-g-a-r-d-e.com/admin` ([what is where](../docs/UI.md#the-admin-pages)).

## Visitor policy (operator decision #1)

No visitor features. Anonymous visitors can only see the invitation/sign-in entry, request a waiting-list invitation, sign in, or use an invitation/reset link. They see no items, no users, no search, no downloads, no shelves. Every other route redirects to sign-in; APIs return `401`.

"Public" item visibility therefore means **visible to all approved signed-in members**. "Private" means owner and admin only.

## Accounts and registration

1. Visitor submits `/waitlist`.
2. With double opt-in on, an `email_verification` mail is sent. After confirmation the request becomes visible to the admin with a verification mark.
3. Admin approves → single-use invitation token (hash stored, 7-day expiry) + `waitlist_approved` mail.
4. Applicant opens `/register?token=…`, chooses username/display name/password → member account created and signed in.
5. Passwords are Argon2id. Sessions are opaque, server-side, HttpOnly/SameSite cookies; idle 7 days, absolute 30 days. CSRF is double-submit cookie + `X-CSRF-Token`.

## Uploads

- Approved members upload a book or journal from `/me` → uploader.
- Supported books: PDF, EPUB, MOBI, AZW, AZW3, FB2, DjVu, TXT. Journals: PDF, EPUB or DjVu. The library makes a file that the reader opens from [each other form](#books-in-other-forms).
- The page sends a file [in pieces of 16 MB](../docs/VAULT.md#an-upload-comes-in-pieces), because Cloudflare refuses requests of more than 100 MB.
- Bytes stream to `data/vault/uploads/<item-uuid>/original.<ext>` on the library host; metadata is stored in `data/user-library.sqlite3` (SQLite WAL + FTS5, `schema.sql` from the final design).
- Uploaded items never enter the legacy torrent/transfer pipeline. They have no auto-clear timer.
- New uploads are private by default. Books and articles of the librarian [become public by themselves](#the-intake); owner can switch to public (all approved members) at any time. Delete is soft delete with 7-day grace; public access ends immediately.
- File downloads require an approved session. Visitors receive `401`. Other members cannot see private items.
- Found books, downloads and public books of other members come into the vault without an upload: [VAULT.md](../docs/VAULT.md).

## The Reading Room collection

The operator's `I:\The Reading Room` snapshot is indexed into `items` and `item_files` by `reading_room.py`. The initial import reads `00_Manifests/asset_manifest.csv` and file names, calls no model, and uses no LLM tokens. Only the [pass over the scans](#scans-in-the-reading-room) and the volume-series refresh read first pages; that work stays local. `reading_room.analyze_asset()` derives working titles and authors from the collection folder and filename, then stores a Chicago-styled naming recommendation in `enrichment_suggestions` (`source='local'`, `prompt_version='reading-room-filename-v3'`) and in `items.extra.naming`. The recommendation includes a suggested filename such as `Ludwig Wittgenstein - On Certainty.pdf`.

**Collection rule:** The Reading Room indexes books and journals only. PDF, EPUB, TXT, MOBI, AZW3, FB2 and DjVu are eligible; images, recordings, office documents, spreadsheets, slide decks, ZIPs and shortcuts are not. Administrative/teaching/student-work collections (`____PAINTING HANDBOOK`, `____PHD - Official Admin`, `___MFA - Synthetic Encounters`, `Gramsci_s Democratic Theory`, `The Stack`), research proposals and research questions, theses, standalone abstracts/contents/indexes/notes/covers, and recording posters/screenshots are filtered out. Near-duplicate works are collapsed by normalized title and author, keeping the best-quality PDF/EPUB copy. The cleanup for the initial snapshot lives in `reading_room_cleanup.py` (`--apply` required to write; dry-run by default).

All imported assets are owned by the librarian, `visibility='public'`, and `metadata_state='ready'`. Approved signed-in members see them through `client-state`, the shared search surface, item pages, and `/api/v2/items/<id>/download`. Existing files stay in `I:\The Reading Room`; their `item_files.storage_key` begins with `reading-room/` and the download route resolves that prefix against `BABEL_READING_ROOM_ROOT` with traversal checks. Eligible PDFs/EPUBs/TXT are indexed as `book` or `journal` only; non-book kinds remain in the shared schema for ordinary uploads but are not imported from this collection.

Parser `reading-room-filename-v3` stores Chicago-styled titles and authors, removes `Copy of` and download-site suffixes, reads an author from a `Name. Title (year)` filename, and leaves `keywords` and `subjects` empty when the filename proves no subject. It accepts a filename year only at the end of the name and rejects a month or a `to …` range, so a historical date such as `1583 to 1960` is not stored as the publication year. The format extension and collection folder are provenance, not keywords. `reading_room.py --refresh-derived` re-applies the parser to old local suggestions. The server runs the same safe refresh at startup: it changes only rows whose metadata still matches the old filename-derived suggestion, and rebuilds the FTS index after updates. Member-edited rows are skipped.

For a folder of volume-prefixed PDFs, `series_ocr.py` reads the first eight OCR text pages and finds the line repeated as a running header in most of the volumes. A shared header becomes the series title; each item gets a distinct title such as `Example Report, Volume 12: Annex 1: Subject 1583 to 1960`, the volume and part in `extra.series`, and the publication year from a printed or copyright imprint in the group. It runs after the safe metadata refresh, skips groups already tagged with the OCR series source, and ignores member-edited rows. A group that has no shared running header is left unchanged.

The first import is idempotent and can be repeated:

```powershell
.venv\Scripts\python.exe babel\reading_room.py
```

### Google Drive monitor

`babel/reading_room_sync.py` monitors `The Reading Room` Google Drive folder (`0B-rOYbaelc9xOWFzV1BjRjJiM00`, resource key `0-JQeqjd3aIj4mN40z4GXPkw`) for future activity. It scans folder metadata recursively with the connector's OAuth token, stores the current remote inventory in `reading_room_remote_files`, and renders `00_Manifests/google_drive_index.json`. The baseline pass records existing remote files without downloading them and links matching local snapshot assets by path, source member, filename/size or checksum. Later passes enqueue new files and files with changed content. The checksum from Drive decides: when it is the same as the checksum of the local copy, the file stays `indexed` and only the new version number is stored. The monitor calculates a missing local MD5 sum once. If the library [exchanged the file](#two-page-sheets) for a better one, the sum of the original in `replaced_file` counts, so that a new version number of the old file does not bring it back. Google documents, sheets and slides are never books: Google often makes them itself from a PDF, with a broken layout and only the first pages. They are not imported. Files that did not fail yet are downloaded first; then the files that failed, the oldest attempt first. A Drive resource key is stored with its file and sent with each read and download. The monitor downloads each pending file with checksum checks, stores future files under `I:\The Reading Room\Incoming\<Drive folder path>\<safe filename>`, and inserts a private item with a details job. [The intake](#the-intake) then decides. A new file whose name or title is the same as a book here is not downloaded; the file names of all books count too, also after their titles were corrected. Junk names (`.DS_Store`, `._*`, `.icloud`, partial downloads) are ignored. Removal is recorded in the remote index without deleting the local library copy.

#### The intake

`intake.py` is a lane of the worker. The owner decided on 29 December 2026 that no import skips the worker and that there are no duplicates, except true variations of an edition.

1. **Details first.** A file from Google Drive gets its details as an upload does. Until then it is private.
2. **Is the book here already?** The text is compared with the books that share its words (`data/text-marks/`), whatever their titles are, and then with the books of the same title, author or ISBN, with the rules for [books from a reMarkable](#books-from-a-remarkable). If the library has the book, the entry and its copy in `Incoming` go, the file on Google Drive stays, `last_error` in `reading_room_remote_files` names the book, and a Windows notice tells the owner. A copy with notes stays.
3. **Then public.** All others become public, with the rules of step 4. An entry that waits under Needs review stays private until a person confirms it.
4. **Books and articles of the librarian are public.** The owner decided on 1 January 2027 that each book and each article in the account of the librarian becomes public by itself, from each source. It waits for its details, for the [cut of a set](#sets-of-books) and for the check for [second copies](#second-copies-of-a-book-that-is-here). Then `book_text.py` looks for highlights, ink and notes inside the file (annotations of a PDF, notes of calibre in an EPUB), because each member who opens the file would see them. A file with such marks stays private (`extra.marked_file`), and a Windows notice names it. The notes that a person makes in the reader are not in the file, and only their account gets them. **A thesis never becomes public by itself**, whatever the degree is. `published.is_thesis` reads the first 8 pages: a page with at most 1,500 characters that says that the work was handed in for a degree, or a cover that calls the work a thesis. The details also decide if the subtitle or the description starts with such words. A book that a publisher made from a thesis is a book. A thesis stays private (`extra.thesis_file`), and a Windows notice names it. An item that a person made private again stays private. Books of other members are private as before.
5. **Gaps.** When the worker has nothing else to do, the lane looks for entries of any origin that never had a details job and have no author, year or publisher (for an article: journal). One at a time goes to the worker, and after 15 of them the lane rests for 150 seconds, so that a new version can go live. It fills empty fields only, and only if the title in the file is the title of the entry; a title that was cut off is completed. A book moves to the journals only if the file names its journal, or if it is a text of up to 40 pages (see [What the worker decides alone](#what-the-worker-decides-alone)). The entry stays visible, does not go to Needs review, and each is asked for once with each new recipe (`extra.gaps`, `extra.gaps_recipe`). An ISBN in a book from before 1967 counts only if a catalogue has it with the same title: an introduction often cites other books. A number of ten digits counts only with the word ISBN or SBN, or with the four groups of an ISBN; a number in a web address counts only directly after the name of the site. An ISBN on the imprint page is stronger than one on another page. One volume does not take an ISBN from a catalogue if the file does not name the volume: it is often the number of the set.

`BABEL_INTAKE=0` sets the lane to off.

The `Babel Reading Room Sync` Windows task runs the script every 10 minutes and logs to `babel\logs\reading-room-sync.log`. Manual runs:

```powershell
.venv\Scripts\python.exe babel\reading_room_sync.py --baseline --no-download
.venv\Scripts\python.exe babel\reading_room_sync.py --no-download
.venv\Scripts\python.exe babel\reading_room_sync.py
.venv\Scripts\python.exe babel\reading_room_sync.py --quiet --limit-downloads 5
```

## Enrichment worker and DeepSeek v4.1

`worker.py` polls the job queue, claims jobs transactionally, updates its heartbeat, extracts local metadata with open-source libraries (`pypdf`, `lxml`), and stores an editable suggestion.

**Real covers** (owner decision of 27 December 2026): the library shows the cover of the book's own file if it has a reliable one; see [Covers](#covers). This replaces operator decision #11, "No cover images". The same old decision excluded OCR. The owner changed that part on 25 December 2026; see [Scans](#scans).

Worker `0.7.0` uses prompt `metadata-v4`. It cleans extracted text, keeps the input limit on a paragraph boundary, and reads up to 60,000 characters. A confident model result becomes ready unless its kind conflicts with the item or the model reports `kind_conflict`, `conflicting_metadata` or `multiple_candidates`. Advisory notes such as `missing_journal_masthead`, `no_publication_year_printed`, `truncated_text` and `filename_hint_year_unverified` stay on the suggestion but do not hold the item in review. When the member later changes an item between book and journal, the server re-evaluates the finished job against the new kind. Startup performs the same reconciliation once for existing rows.

For journal articles, the worker can complete missing masthead fields from a high-confidence Crossref title and author match. It fills only empty fields (`journal_name`, `issn`, `volume`, `issue`, `pages`, `doi`, `year`) and removes the resolved absence warnings. Set `BABEL_CROSSREF_ENABLED=0` to disable the lookup, or `BABEL_CROSSREF_URL` to use another endpoint. A failed lookup leaves the model result unchanged.

**Secure box for the API key:** [`secrets.env`](secrets.env) is NTFS-restricted to the current Windows user. It already carries the official DeepSeek base URL and current Flash model name; only the API key is blank:

```ini
BABEL_LLM_MODEL=deepseek-flash
BABEL_LLM_BASE_URL=https://api.deepseek.com
BABEL_LLM_API_KEY=
```

Per the official DeepSeek docs (`https://api-docs.deepseek.com/`): OpenAI-format base URL `https://api.deepseek.com`, current models `deepseek-flash` (served by DeepSeek-V4.1-Flash-1214) or `deepseek-v4-pro`. Put the key from `https://platform.deepseek.com/api_keys` after `BABEL_LLM_API_KEY=`, then restart `Babel Enrichment Worker`. Until a key is present the worker runs in local-only mode (`source: local`, suggestions marked "Needs a look", fully editable manually). When configured it calls `https://api.deepseek.com/chat/completions` with JSON Output and thinking disabled, validates the response against `enrichment.schema.json`, and falls back to local suggestions on provider/schema failure. No key is stored in the DB, logs or frontend, and the worker reads this file itself - it does not use the DeepSeek Harness or its API connection. Never commit `secrets.env`.

**Current status:** a DeepSeek key is saved. `/models` returned `deepseek-flash` and `deepseek-v4-pro`, and one real extraction through `worker.call_model()` returned validated metadata for a synthetic book in ~1.4 s. The worker was restarted after the key was saved and now advertises `deepseek-flash` with LLM enrichment enabled.

### What happens to an upload

No step needs a person unless the last one says so.

1. **Read.** MOBI, AZW, AZW3, FB2 and DjVu files [become an EPUB or a PDF](#books-in-other-forms) first. The details wait for the first try. PDF, EPUB and TXT are read directly.
2. **Recognise.** A PDF with a usable text layer skips this step. A scan, or a text layer that is mostly not letters, goes to the [OCR engine](#scans).
3. **Find the imprint.** `imprint.py` finds the copyright, imprint or colophon pages, at the front or in the last pages, in several languages.
4. **Describe.** The model service gets the opening text and the imprint. The order of authority is: title page, imprint, the rest of the text, data in the file, file name.
5. **Check against the book.** For a book, a year or ISBN that is not printed in it is removed. An ISBN must have a correct check digit.
6. **Complete.** `catalogue.py` looks for a title, author, year, publisher or ISBN only when the book does not give it. The ISBN must belong to the edition of the same year and publisher. A year in the file name can choose the edition if the publisher is known or is also in the file name, and an ISBN in the file name if a catalogue has it for the same work. It asks Open Library and Crossref, first by ISBN, then by title and author. If title, year and publisher are known but no ISBN, it asks the Library of Congress too (its search service has no encrypted address; `BABEL_CONGRESS_URL` names another one). A record with more than one year counts as the last of them, because it describes a later edition. A volume takes an ISBN only from a record that names the same volume, and from its own pages the number that is printed for this volume, not the number of the set. For articles, `scholarly_lookup.py` asks Crossref by DOI, then by title.
7. **Use.** `details.py` writes the details into the entry. It fills empty fields and replaces a title that came from the file name. It moves an article that was added as a book to the journals, and the other way round. A file name that has no word in common with the title becomes `Author - Title`; the old name stays searchable. `plain_title.py` removes leftovers from each found title: the author, copy numbers, file endings and names of download sites. A mark such as `(excerpt)` or `(selected pages)` becomes the keyword `excerpt`.
8. **Cut.** A scan with two pages on each sheet becomes a file with single pages. See [Two-page sheets](#two-page-sheets).

**Books that the model refuses.** DeepSeek does not answer about some political subjects, for example the protests of 1989 or the Cultural Revolution. The worker then uses no model: it takes the printed DOI or ISBN and reads the details from Crossref or Open Library. The title of the record must be printed in the book. Without a printed number the entry waits under Needs review.

A PDF that the first reader cannot open goes to the scan reader, which accepts more damaged files.

What a person typed is never replaced. A found book first shows the details of the listing. If the model is sure, the title page and the imprint replace title, authors, year, publisher and ISBN, but only where the listing is still unchanged. The entry stays private until its owner publishes it.

An entry waits as **Needs review** only if it has no title of its own and the model is not sure of the title or reports two possible works, or if the model service does not answer. A person who writes a title ends the review.

#### What the worker decides alone

1. **Book or article.** A doubt about the kind stops nothing. A text of up to 40 pages without an ISBN is an article if the model says so and the title agrees, or if its printed page numbers start at 10 or later: then it is a part of something larger. A chapter is an article too; `journal_name` is then the name of the book. A volume of a set stays a book.
2. **The pages as pictures.** If the text cannot be read, or a book has no imprint page in its text and lacks a year or a publisher, the scan reader reads its first pages one time. The imprint is often a picture.
3. **Which printing.** Crossref gives details only for the text in the file. The page range in the record must agree with the page numbers printed on the last pages of the file; for a chapter, and for an essay that was stored as a book, this is a condition. A record from another journal, a short notice and a reprint with other page numbers are refused.
4. **Authors.** An author from a catalogue counts only if the surname stands in the text or the name of the file. A part of a report often has the same title as a book of somebody else.
5. **Trouble of a service.** If Crossref does not answer, the job waits and tries again. A job that failed because a service or a drive was away is tried again after 6 hours, for 14 days.

#### The backlog

`backlog.py` says for each entry what is open: the title is not clear, the file does not open, its format or text cannot be read, its pages are full of export marks, a service was away, or author, year, publisher or journal are missing. A whole issue of a journal needs no author. The page **Worker** shows only these entries. `POST /api/v2/admin/worker/entries` with `ids` and `action` does one of three things for up to 2,000 entries: `retry` reads them again, `complete` says that nothing is missing (`extra.complete`), and `reopen` takes this back.

**Online details must belong to the same edition.** A record found by ISBN must have the same title and must not contradict the year or publisher that the book gives. Without an ISBN, the title and author must be the same and two catalogues must agree. In all other cases the field stays empty: a gap is better than a wrong detail. `items.extra.details_from` names the source of each such field. The catalogues receive only an ISBN, a DOI, or a title and author.

**The pages of a long article** come from Crossref or from the number printed on its last page. The model reads only the first 15 pages, so a range that is shorter than the file and is not printed in the text is not used. `BABEL_CATALOGUES_ENABLED=0` sets the lookup for books to off.

### Scans

A PDF with fewer than 50 characters of text per page, or with [text that cannot be read](#text-that-cannot-be-read), is a scan. The worker reads its first 8 pages, and the last 3 if no imprint is among them, with [Unlimited-OCR](https://github.com/baidu/Unlimited-OCR) on the graphics card of this PC. The text then goes through the same steps as the text of any other book. No page image leaves the PC. The text goes to the configured model service, like the text of any other book.

| File | Role |
|---|---|
| `ocr_queue.py` | The waiting line for scans, in the table `ocr_jobs` |
| `ocr_engine.py` | Installs, starts, uses and stops the engine |
| `ocr_render.py` | Makes page images in a separate process and skips blank pages |
| `full_text.py`, `text_layer.py` | [Full text of a scan](#full-text-of-a-scan) |

**Installation is automatic.** The first scan starts a download of approximately 3.5 GB into `data/ocr/`. Each file has a fixed version and SHA-256. The feature is on when the PC runs Windows and has an NVIDIA card. `BABEL_OCR=0` in `.env` sets it to off.

**The engine is version 1 of the model, 4-bit, in standard `llama.cpp`.** Version 2 needs a patch that `llama.cpp` has not accepted. On 14 book pages with known text, the 4-bit and the 8-bit files each found 98.3% of the words. The 4-bit file uses 4.9 GB of graphics memory, the 8-bit file 6.2 GB.

**The prompt must be exact.** The chat endpoint of `llama.cpp` puts a line break between the image and the instruction. The model then invents a first sentence. `read_page` therefore uses `/completion` and starts the answer with `<|det|>`. Without that start, the 4-bit file returned nothing for 4 of the 14 pages.

A scan takes 15 to 35 seconds. The engine loads in 4 to 10 seconds. If it is not ready after 60 seconds, it is started again, 3 times at most; `data/ocr/engine-failed.log` then has the output of the last failed start. It stops after one minute without work, and Windows ends it if the worker dies.

### Full text of a scan

The first reading of a scan covers only its front and back pages, because the details need no more. `full_text.py` then reads all other pages in the background and puts the words into the file, so the book can be searched, selected and copied. It covers uploads, books from a reMarkable and the Reading Room. The owner decided this on 28 December 2026: at that time, 301 of 3,409 PDF files had no text.

1. **Look.** One time for each PDF, after its details are ready and the [cutting](#two-page-sheets) is done. If at least 40% of 24 sample pages have fewer than 60 characters, it is a scan (`scan`). All pages below 60 characters are read, and the pages with [text that cannot be read](#text-that-cannot-be-read). A page that has [only a licence line](#one-line-on-each-page) counts as a page without text. The others stay as they are.
2. **Read.** The [OCR engine](#scans) reads 12 pages at a time, only when no upload, no reMarkable scan and no Reading Room scan waits. Books on a shelf of a reader come first, then short books. Each answer is stored at once in `data/full-text-answers/`, so the work goes on at the same page after a restart. A page with a long list of short, similar entries can make the engine repeat itself until its limit; such a page is halved at a white gap and read in parts, down to a quarter of the page. A page that fails 3 times stays without text. The lane waits 5 minutes if the graphics card has less than 700 MiB free.
3. **Place.** The engine gives a box for each paragraph, not for each line. `text_layer.py` looks for the printed lines in the box, also if the page is slightly turned, and shares the words between them by their width. An answer with far more words than the box can hold is a repetition and is not used. Words that the page has already are [not put there again](#one-line-on-each-page). On an empty page the engine sometimes invents one paragraph about the cash management of a company, always with nearly the same words; this paragraph is not used (on 30 December 2026 it stood on 8 pages of 7 books).
4. **Write.** The words are invisible text over the page. The page picture does not change.
5. **Check.** Each page must look exactly the same as before, and at least 90% of the new letters must come back from the new file. A page that loses letters, for example calligraphy with characters that touch, stays without text; `reason` names it. If a page looks different, or more than a quarter of the pages lose letters, the file does not change. A damaged page that no program can open becomes an empty page, so the page numbers stay the same; the file from before is kept as always.
6. **Exchange.** As for [two-page sheets](#two-page-sheets). The file from before goes to `data/uncut-originals/`, but not if the book has a kept original already. The cover stays, also if a person chose or refused it. A [file with notes](#a-file-with-notes-stays) is not exchanged.

A file that failed waits for a better version: change `RECIPE` in `full_text.py`, and the worker tries all of them again at its next start, with the pages that it has read already.

The table `full_texts` has one row for each file, and `GET /api/v2/admin/worker` shows the counts in `full_texts`. `BABEL_FULL_TEXT=0` sets it to off.

#### Text that cannot be read

Some pages look right, but the text behind them is nonsense: the font map of the file is broken, or an old text recognition failed. No search finds a word there. `is_garbled` in `text_layer.py` is the one rule for this. The first reading of an upload uses it too.

- **The rule counts letter pairs.** In each language with Latin letters, approximately 100 pairs such as `th`, `en` and `de` make most of a text. A page with 200 signs or more cannot be read if these pairs are less than 8% of its signs. Thus the rule also finds a text in which each letter became a different letter. A count of letters or odd signs does not.
- **Not judged:** a page with more than 30% of its text in another script, a page of numbers, and a short page. A row of equal signs, for example the dots in a table of contents, counts as one sign.
- **The book decides.** One page of formulas or code can look like nonsense. Thus a book is garbled only if this is true for 10% of its pages with text. In a garbled book the limit is 20%, and pages with 20 signs count too.

On 2 January 2027 the rule found 21 of 3,638 PDF files, and a sample of the text of each one was nonsense. The rule before it counted letters. On three pages in the middle it found 11 of the 21, and page by page it called pages in 531 books nonsense.

**The new words take the place of the old text.** `Silence` in `text_layer.py` gives the page copies of its fonts. In the map of these copies, each sign is a space. The drawing does not use the map, so the picture stays the same. Then the words of the engine go over the page, as for a scan. The check compares these pages at 1,600 pixels, and no letter of the old text can be there. A page stays as it was if its words from the engine cannot be read, or if a font without its own shapes is drawn by its map.

**Files from before.** The column `rule` has the number of the rule that looked at a file. For a file with a smaller number than `RULE` in `full_text.py`, the lane tests the words in the [index of book pages](../docs/BOOK_PAGES.md) and opens no file. Only a garbled book, or a book with [only a licence line](#one-line-on-each-page), goes back to step 1. If you change the rule, increase `RULE`.

#### One line on each page

Some files are pictures of pages, and their only text is a line that the publisher or the download service put on each page. Such a line has 70 to 370 characters, so a limit of 60 characters does not find these files, and the search finds only the line. `bare_pages` in `text_layer.py` has the rule.

- **Three words in a row.** The line is each run of three words that stands on at least 25% of the sample pages, and on three pages or more. All numbers count as equal, because page numbers, dates and times change from page to page. The limit is not higher, because a file can have two or three forms of its line. Single words are not sufficient: "the" and "of" stand on each page too.
- **The page has nothing else.** A page counts as bare if less than 20 characters stay without the line, for example a page number in Roman numerals. A page with 550 characters or more is a text, not a line.
- **The book decides.** At least three sample pages must have only the line. Then these pages count together with the empty pages, and the limit of 40% is the same as for each scan. Running heads, captions, slides, forms and tables stay below it.
- In such a book, pages with less than 300 characters of their own are read too. The first page of an article often has a second line of its publisher.

**The line stays, and it comes only once.** The engine also reads the line in the picture of the page. `standing` gives the places of the text that the page has already. A paragraph of the engine goes away if half of its words or more stand on these places. From other paragraphs, only the words on these places go. Old text that is higher than 5% of the page is a watermark and takes no words away. Nothing of the old text changes, so this is also correct for fonts that are not in the file.

On 2 January 2027 the rule found 9 files with 1,500 pages among 3,202 PDF files that the lane had not changed before, and no other file. It also found 5 files whose text cannot be read.

#### A file with notes stays

The notes of a reMarkable show only on exactly the same file. Thus `noted_files.py` stops the exchange in these cases:

- The book came from the tablet, or the file, or an earlier edition of it, is in the list of files of the tablet (`identity.sqlite3`).
- A member has marks or a bookmark in the file or in an earlier edition.

The worker asks this before the work and again immediately before the exchange. If the list of the tablet cannot be read, the book waits for one hour and nothing changes.

The words of such a book go to `data/page-texts/<sha256>.json`. The search in book pages, the agent desk and the X-ray use them in place of the text in the file. The reader cannot select them. They go away with the last entry that has the file.

### Books in other forms

The reader opens EPUB, PDF and text. `format_lane.py` makes such a file from each MOBI, AZW, AZW3, FB2 and DjVu file in the library, from an upload, the Reading Room folder or another source. A download becomes its new form before it comes into the vault. Both ways use `ebook_convert.py`.

| From | To | How |
|---|---|---|
| MOBI, AZW, AZW3, LIT | EPUB | Calibre, then `epub_finish.py` |
| FB2 | EPUB | `fb2_epub.py`. Calibre, if the file is too damaged for it |
| DjVu | PDF | `djvu_pages.py` with the decoder of DjVuLibre |

**The new EPUB must read like a good EPUB of a publisher.** Calibre changes no font size, adds no cover and guesses no chapter. `epub_finish.py` then does what the [reader](../docs/READER.md) needs:

- The entries of the contents become true headings. A book without contents gets them from its own list of links, or from its headings.
- A style that means italic or bold becomes a tag, so the reader sets it in its own type.
- Empty paragraphs become space. Boxes in boxes become one box.
- A note is marked as a note and stands under the text. Its link back goes away, because the reader does not need it.
- The words of each page must be the same as before. If they are not, the file stays as Calibre made it.

`fb2_epub.py` reads the marks of FB2 directly, because they say more than Calibre keeps: parts and chapters, notes, epigraphs, poems, quotations, breaks, pictures, translator and series.

**A DjVu page keeps its layers.** The paper is a JPEG. The ink is one sharp layer for each colour, in the full size of the scan. The text layer, contents, links and page numbers of the DjVu file come with it. The program then draws up to 13 pages of both files and compares them. If they differ, the DjVu file stays. The PDF is 6 to 12 times as large as the DjVu file. A scan without words goes to the [OCR engine](#scans) as any PDF, and [two-page sheets](#two-page-sheets) are cut.

**Nothing is lost.** The original goes to `data/converted-originals/<sha256>.<ext>`. In the Reading Room folder it stays where it is, and the new file stands beside it. `items.extra.replaced_file` and the audit log name it. `page_cuts` remembers which file became which, so the same original is known when it comes again: there is no second record. A download tells its original in the header `X-Made-From` (SHA-256 and MD5).

**If it fails.** A damaged or locked file keeps its form, and `page_cuts.reason` says why. A short trouble is tried again. If a tool is missing or the disk has less than 4 GB free, the lane waits one hour and tries again, without an end. The details of the book do not wait for that.

`djvu_tools.py` gets the decoder one time: five packages of MSYS2 with fixed checksums, 6 DLL files, in `data/djvu/` ([UPSTREAMS.md](../docs/UPSTREAMS.md#djvulibre)). Each file is read in a process of its own with low priority.

`BABEL_CONVERT=0` stops the lane. `BABEL_DJVU=0` stops DjVu only.

### Sets of books

The owner decided on 1 January 2027: a file that holds several books becomes one entry for each book, without a question. `box_lane.py` looks at each EPUB and PDF in the library, from each source: an upload, a download, a reMarkable, Google Drive or a tool. It looks at a MOBI file after it became an EPUB, and at a PDF after its pages are single and have text. The details of an EPUB wait until this is done.

1. **What a set is.** The parts at the top of the contents are books if each was published as a book. `box_set.py` looks for the imprint page of each part: a block of library data, or an ISBN with the signs of a rights page. At least two parts must have different ones, and at least half of the parts and half of the text must have one. A part without an imprint then belongs to the set too, if it is long enough.
2. **What a file says about itself.** A file can also say how many books it has, with a word for a set (`套装`, `box set`, `omnibus`). If the contents have exactly this number of long parts with different titles, it is a set.
3. **What stays one book:** chapters, essays, collected works with one imprint, parts with the same ISBN and no name of their own, and the two halves of a work (`上` and `下`). Volumes with their own name or their own ISBN are books.
4. **The cut.** Each book gets its pages, pictures, styles, contents and ISBN. Links to other books of the set go away. The first picture becomes the cover, but not if it is a plain title page. Then the [search for covers](#covers) looks for the cover of this edition. A PDF is cut at its bookmarks.
5. **No word is lost.** The program reads each new file and compares each page with the set. If one word is missing, or if the set has much text that belongs to no book, the file stays whole. `box_sets.reason` says why.
6. **Into the library.** Each book goes through `vault.store` with the owner and the visibility of the set. It gets its details, its cover and the check for [second copies](#second-copies-of-a-book-that-is-here) as any new book. `items.extra.from_set` names the set.
7. **The set** goes to the trash for the usual number of days, and a Windows notice names the books. Its file stays in `data/set-originals/<sha256>.<ext>`. If a person restores the set, it stays. If the same set comes again, it makes no second books.

A set with notes, or in the vault of a member, stays whole. A set whose contents do not separate its books stays whole too.

On 46 real sets, the lane found all 385 books and lost no word. On the library of the owner (686 EPUB and 3,624 PDF files), it found two sets, one of five and one of 14 books. It called no other book a set.

`BABEL_BOX_SETS=0` stops the lane.

### Two-page sheets

`cut_lane.py` looks one time at each new PDF, from an upload or from the Reading Room folder, after its details are ready. `page_cut.py` does the work in its own process with the PDF renderer of the [OCR engine](#scans).

1. **Decide.** Most pages must be wide, and most of 12 sample sheets must have text on both sides of a clear gap near the middle. A file is left whole if it is not sure: picture books, slides, a wide page with columns, a fold that moves, and languages that can run from right to left.
2. **Cut.** Each sheet becomes two pages that show the two sides of the same image. No pixel is changed or compressed again. The sides overlap by 0.8% of the sheet. The searchable text goes to the page on which it is printed. A sheet with a picture across the fold stays whole. A slanted shadow at the fold is cut through if the page on one side is empty.
3. **Check.** The two pages must be as dark as the sheet, and the number of pages must be correct. If not, the file does not change.
4. **Exchange.** The original goes to `data/uncut-originals/<sha256>.pdf`. `items.extra.replaced_file` and the audit log name it. Notes of readers follow the [rules for a new edition](../docs/READER.md#a-new-edition-of-a-file).

The table `page_cuts` has one row for each file: `cut`, `whole` with the reason, or `failed` after 3 attempts. It also knows the cut copy of an original, so the same upload does not make a second entry. Files that were in the library when the table was made are marked `whole` and are not touched.

**Export marks.** Some PDFs are a printout of a text database: lines such as "Page Break 12" and "Page 12" stand between the words. For a file that stays whole, `page_cut.py` reads 8 pages. If they have 3 or more such lines for each page, and more than half of the pages have one, the entry gets `items.extra.export_marks`, and the page **Worker** shows it as "Pages hard to read". A new file for the entry or **Mark as complete** ends this. On 2,148 PDFs of the library, this found the 13 damaged files and no other.

On 377 files that were sorted by eye, the decision had no wrong cut and found 9 of 10 two-page books. `BABEL_PAGE_CUT=0` sets it to off. It needs the OCR engine, so `BABEL_OCR=0` also stops it.

### Books from a reMarkable

`remarkable.py` takes new books and articles from the folder that the reMarkable desktop app keeps in step with the tablet. The setting `BABEL_REMARKABLE` in `.env` names that folder, for example `%APPDATA%\remarkable\desktop` written out in full. Without it the lane is off, so a second library never reads the real folder. The folder is only read.

`BABEL_REMARKABLE_ALSO` can name a second folder of the same form. babel-paper fills it with new books that came straight from the tablet, over USB or Wi-Fi. The two folders are one list: a document has the same id in both, so it has one row and becomes one book. If a document is in both, the first folder decides its name, place and file. It does not matter which one is earlier.

1. **Look.** Once a minute. The first look marks everything that is there as `known` and takes nothing. Notebooks, templates and the trash are not looked at. The app does not have to stay open: new files arrive when it is opened, and a file whose end is missing waits for the next time.
2. **Sort.** A tablet also holds private papers. `published.py` decides on this computer, without a model service, from printed signs: ISBN, imprint, DOI, journal line, publisher, or an author who is in the library already. A thesis, a form, a letter or a diary counts against it. The [scan reader](#scans) reads a scan first. A document without enough signs is `left_out`; its text does not leave the computer.
3. **Add.** The document becomes a private book of the owner of the library and goes through the [same steps as an upload](#what-happens-to-an-upload).
4. **Compare.** When the details are ready, `book_text.py` looks for 60 short passages of the new text in each book with the same ISBN, title or author. If the library has the text, the new entry is taken back (`double`). The same edition needs 30% of the passages, because scans are read with errors. Another edition needs 85%: the volumes of a revised edition share 67% to 78% with the old one and stay. A short text that is a part of a larger book needs 50%. Another translation stays. A scan has no words in its file, so the [scan reader](#scans) reads the front and back pages of each scan that can be the same book, also of one in the library, and the words are compared: 75% is the same book, less than 10% is another one. In a trial, five books in two different files gave 92% to 100%, and five pairs of volumes from the same series 3% to 57%. `front_texts` keeps what was read. Only if the pages cannot be read, or the answer is between these limits, do title, author, volume number and length decide. This cannot see an unnumbered volume, so such a document is `left_out` with a notice, and the owner can still add it.
5. **Mark.** A part of a book gets the keyword `excerpt`: the name says so, or the file is much shorter than the edition in Open Library.

**The owner decides with a folder.** A document in a reMarkable folder named `收录`, or in a folder inside it, is always taken. A Windows notice names each document that was left out.

The table `remarkable_documents` has one row for each document, without its name. `GET /api/v2/admin/worker` shows the counts in `remarkable`. A book that the owner removes does not come back.

**The library has the lasting copy.** It stores its own copy of each file. A book that is removed from the tablet stays in the library; only a person can delete it there. The comparison can take back only the entry that it has just made, never an older one, and not an entry with notes.

On 1,673 documents that were sorted by hand, the rules took 95% of the readable books and articles and no private paper. They also took some guides and reading lists.

### Excerpts of a book that is here

The owner decided on 28 December 2026 that an excerpt is not kept if the library has the whole book. `excerpts.py` checks this for all books and articles of the owner of the library, also when the whole book arrives later.

1. **Marks.** `book_text.py` reads each file once and keeps one of 64 word sequences as a number (`data/text-marks/`). Two files that share enough of them are compared.
2. **The same pages.** An excerpt has the pages of the book: each page starts and ends at the same words. At least 80% of its words and 70% of its pages must be the same (50% if it has the name of the book). The same text in another print, for example the journal version of a chapter, breaks its pages at other places and stays. On 33 real pairs, true excerpts had 71% to 100% equal pages, and other prints 0% to 27%.
3. **Named source.** An entry with the keyword `excerpt` that names the book as its source needs 60% of the words only.
   A loose cover or title page (one or two pages, 120 words at most, no ISBN) goes too, if it has the title and the author of a whole book here.
4. **What stays:** a file with an ISBN, library data, DOI, arXiv number or publisher of its own; a file with more than 60% of the pages of the book; an entry with notes or in the vault of a member; the entries of other members; and an excerpt with page numbers of a book that is here only as EPUB.
5. **To the trash.** The entry goes to the trash for the usual number of days, a Windows notice names it, and the audit log names the book. If a person restores it, it stays for ever.

### Second copies of a book that is here

The owner decided on 29 December 2026: no duplicates, except true variations of an edition, and the check is automatic for each new book. The same lane does it with `doubles.py`, for each PDF and EPUB of the owner, from each source: an upload, a reMarkable, Google Drive or a tool. The title of the entry is not important.

1. **The same text.** The marks find the books that share words. Then `book_text.py` reads both files. They have the same text if 90% of it is equal, or if 85% of the pages start and end at the same words and the number of pages is the same. Thus two scans that were read differently are found too.
2. **The same edition.** An ISBN that both files print decides: the entries can be wrong. If the printed ISBNs are different, both stay. Without one, the printed years, ISBN, year, publisher, volume, issue and DOI must agree. An EPUB and a PDF, two volumes, and a preprint and its publication are variations.
3. **Which copy stays:** the copy with notes, then the copy on the shelf of a reader, the public copy, and the older one. A copy that has more than 3% less text never replaces the fuller one.
4. **What never goes:** an entry with notes or in the vault of a member, an uploaded PDF with highlights or ink, an entry of another member, and a copy that a person restored. If this applies to both, both stay.
5. **To the trash.** The second copy goes to the trash for the usual number of days, and a Windows notice names the book. The entry that stays gets the details that it did not have. It becomes public if the other one was public, but not if it is a thesis. If highlights or ink are in the private file and the other copy is public, both stay.

On the library of the owner (4,013 entries, 18 second copies that a person had confirmed), the check found 16 of the 18. The other two, a draft with other pages and an essay with two different years, stay for a person. It also found one more second copy, and it called no other book a second copy.

`BABEL_EXCERPTS=0` sets both checks to off.

### Scans in the Reading Room

The owner decided on 25 December 2026 that the worker also reads the scans that were in the Reading Room on that day. `reading_room_scans.py` does this one time, when no uploaded scan waits.

1. The first start makes a list of all PDF files of the collection in the table `reading_room_scans`. PDF files that arrive later are not added.
2. A separate task opens each book one time and looks for a text layer. A book with text gets the status `has_text`. Nothing is sent and nothing changes. This needs no graphics card, so it also continues when the engine is not available.
3. For a scan, the text of the first 8 pages goes to the model service.
4. The answer fills empty fields only: authors, language, year, publisher, identifiers, keywords and subjects. Title and description do not change.

A detail is stored only if the model is sure of it and if it is printed in the text that was read. An ISBN must also have a correct check digit. If the title in the answer is a different one, nothing is stored (`unsure`). An entry that a person changed is not touched (`skipped`).

The stored details are also in `items.extra.scan_details`. With them, a later refresh of the file names keeps the details, and all of them can be removed again.

The entries stay public and ready during the pass. They are not in `enrichment_jobs`, because the go-live tool waits for that queue. If the graphics card, the model service or the folder is not available, the pass waits 5 minutes and loses no attempt. `GET /api/v2/admin/worker` shows the progress in `reading_room_scans`.

### Original pages

The [reader](../docs/READER.md#original-pages) sets an EPUB in new type. Some books lose content in this. The worker finds them, and prints each one once as a PDF in the layout of its publisher.

| File | Role |
|---|---|
| `original_pages.py` | The state of each EPUB file, in the table `original_pages` |
| `pages_lane.py` | The lane of the worker: the order, the limits and the clean-up |
| `epub_source.py` | Reads an EPUB file, also for the metadata, and decides |
| `epub_print.py`, `press/` | Prints it, in a child process |
| `closed_browser.py` | Starts a Chrome that [reaches nothing outside](../docs/SECURITY.md#original-pages-in-the-library-of-babel) |

**The order:** books that a member waits for, and these members take turns. Then books that need a print, then files that nobody looked at, the newest first. One book at a time.

**The PDF is a derived file,** `data/original-pages/<SHA-256>.pdf`. It does not count for the quota, and the download stays the EPUB. It is deleted with the last item that has the file. If it gets lost, it is printed again.

| Event | Result |
|---|---|
| The comparison or the print fails | 3 attempts, with 1 and 2 minutes between them. Then the book is a text until a member asks for its pages again |
| The comparison takes more than 5 minutes, or the print more than 20 | It is stopped. This is a failed attempt |
| The file is locked (DRM), its package cannot be read, a page has more than 16 MB, or the print gets larger than 100 MB and 4 times the EPUB | No other attempt |
| One file in the book is damaged, empty or larger than 64 MB | Its readable part is used, or it is left out. The book continues |
| Chrome does not start, the reading engine is not there or cannot set the small made-up book, or less than 4 GB of the disk are free | All books wait 1, 2, 5, then 15 minutes, without losing an attempt |
| The file of the item is not there | The next try is after 1 hour, without losing an attempt |
| The worker stops during a print, or the database is locked at its end | A new attempt |
| The item is in the trash | The book waits |

A member never waits for a pause of more than 2.5 minutes: the book then opens as text.

**Settings** in `.env`: `BABEL_ORIGINAL_PAGES=0` sets the feature to off, and `BABEL_READER=0` also does. Pages that are printed stay in use. The worker uses the Chrome, Chromium or Edge that is installed. `BABEL_CHROME` gives the path of another one. Without a browser, the feature is off.

**API,** for each member who can see the item:

- `GET /api/v2/items/<item>/pages` gives the state: `unknown`, `text`, `coming` with its `share`, `ready` with its size and pages, `failed` or `off`.
- `POST` to the same address puts the file first. With `{"ask": true}`, the server prints any EPUB.
- `GET /api/v2/items/<item>/pages.pdf` gives the PDF.
- `file.designed` of an item tells which form opens: `true` for the original pages, `false` for the text. It is `null` if the server did not look at the file yet.

### Jackets

The worker designs a jacket for each book and paper that is on the Reading shelf of a member and has no real cover. The owner asked for this on 29 December 2026, with the level of a design prize as the goal. The state of the shelf is the order, so books that were there before get one too. "Add to vault", an import, a download and a search do not put a book on the shelf.

| File | Role |
|---|---|
| `jackets.py` | Finds the books, keeps the state in the table `jackets`, and gives the pictures to the pages |
| `jacket_studio.py` | The rounds of the design, the filter for the drawings, and the pictures |
| `jacket-brief.md`, `jacket-reader.md`, `jacket-jury.md`, `jacket-colour.md` | What the designers, the stranger, the art director and the colourist are told |
| `press/ink.js` | Measures the true edges of each piece of type |

- **The rounds.** All persons are Claude Opus 5.6 in Claude Code, with the login of this PC, as in the [issue pipeline](../docs/AUTO_SYNC.md). Each has a context of its own.
  1. Three designers work at the same time. One starts from the argument of the book, one from the words of the title, and one from beauty without a trick. Each draws two jackets as SVG.
  2. A stranger, who does not know the title, says what the eye meets first and what it can read.
  3. The art director sees the pictures and the report of the stranger, and says "print", "develop" or "reject" for each jacket. Its brief has the decisions of the owner as its measure.
  4. The two best go back to a designer with the corrections and the measured edges. The new versions are judged together with the old ones. If necessary, the best one gets one more round.
  5. A colourist gets the approved form and makes six colourings. The brief is the printed colour of Shōwa Japan, with a box of traditional colours, because the owner asked for it on 30 December 2026. The code changes only the colour values, so the form stays exactly the same. The director chooses, and a second turn must be better than the first.
  6. If the director rejects all, three new designers start with the reason. After that, the book keeps the jacket that the browser draws. No bad jacket is shown because it is the best of a bad set.
- **Two rules in code.** The largest letters must belong to the title (`title_leads`). A jacket is printed only if the stranger read the title and the author (`is_read`). The stranger can leave out the subtitle and the years. A jacket that the director approved stays the first choice, also if a later round ranks it lower.
- **What is sent.** Title, authors, language, year, publisher, subjects and keywords, and the main colours of the last jackets. No member, file name, note or text of the book.
- **What the designer can do.** It can only read its own empty folder, and it gets no key of the library. `cleaned` keeps only type on one plain ground, and refuses each letter that is not in the title or the author. A Chrome that reaches nothing outside makes the pictures.
- **The picture** is the same on each device, with the typefaces of this PC. The key is a checksum of the file, the title and the authors. Members with the same edition share one jacket, a new title gets a new one, and nobody else can load it.
- **A finished drawing** is in `data/jackets/<key>.svg`. If it is there before the design starts, the worker uses it and does not ask the designer. If a file there is newer than its pictures, it takes the place of the jacket that is shown.
- **It is not shown** if the book gets a real cover, or if the member chose the stamped cover or a picture of their own. A member who selects the cover picture in the reader gets the jacket. [The 3D book](../docs/READER.md#the-cover-of-the-book) takes a new jacket and its colour by itself.
- **Failures** are in the log and in the column `error`. There are 3 attempts, 10 and 20 minutes apart, and at most 12 books in a day. A missing login or a usage limit costs no attempt: the worker waits 30 minutes.

No setting is necessary. The log of the worker says at its start if the design is on, and with which model. `BABEL_JACKETS=0` sets it to off. `BABEL_JACKET_MODEL` selects another model than `claude-opus-5-6`.

### Covers

The worker makes one cover for each file, for new books and for the books that are in the library already. The newest books come first. The file of the book is always the first source. Only if it has no cover, the worker [looks for the cover of the same edition](#covers-from-outside).

| File | Role |
|---|---|
| `covers.py` | The state of each file, in the table `covers`, and the place of its pictures |
| `cover_lane.py` | The lane of the worker: the order, the attempts and the clean-up |
| `cover_make.py`, `press/cover.js` | Finds the cover and draws it in all sizes, in a child process |
| `cover_search.py`, `cover_find.py`, `weread.py`, `cover_choice.py`, `press/likeness.js` | [Covers from outside](#covers-from-outside) |
| `cover_sense.py`, `cover_model.json` | Decide if a page is a cover, and where the cover lies on the page |
| `frontend/src/ui/Cover.tsx` | [Shows it](../docs/UI.md#10-design-rules), or the jacket that we design for a book without one |

**Accuracy is more important than quantity.** If a file has no reliable cover, the state is `none` with the reason, and the pages show our own jacket.

| Type | The cover is |
|---|---|
| EPUB | The picture that the package names as its cover, or the only picture on the page that its guide names |
| FB2, MOBI, AZW3 | The picture that the file names as its cover |
| PDF | The first page, if the model is sure. The second page, if the first is not a cover and the model is very sure |
| TXT | None |

FB2, MOBI, AZW3 and DjVu files have this only until they [become an EPUB or a PDF](#books-in-other-forms).

A cover must have a long side of 300 px or more. Its width must be between 0.5 and 1.45 of its height. It is never stretched or enlarged.

**The model** looks at the first page as a reader does: how much is white paper, how strong the colours are, where print and pictures lie, what the text says, and how the page differs from three pages inside. It is a small set of decision trees in `cover_model.json`. Python reads it without other packages. The file has only numbers, nothing from a book.

It learned from 3,362 first pages that were sorted by eye. On pages that it did not learn from, 98.4% of its covers were covers, and it found 97.3% of all covers. The rules before it (little text, little paper) found 59%. The pages and the labels are private, so they are not in this repository. `SURE` (0.7) and `VERY_SURE` (0.99) in `cover_sense.py` are the limits.

**The frame.** A page can have more on it than the cover. `frame` in `cover_sense.py` takes away the first three of these, and `press/cover.js` the last:

- the white or black edge of a scan, if a solid picture starts behind it;
- the strip below the cover that sends the reader to the printed book;
- the back and the spine, if a scan shows the full jacket. If it cannot tell the front from the back, there is no cover;
- a line of one colour at an edge, thinner than 0.8% of the cover. A real border is thicker and stays.

**Sizes.** Chrome draws each cover as WebP with a width of 160, 320, 640 and 1,200 px, but never above the resolution of the source. A page takes the size that fits its screen. A cover on a shelf has 3 to 30 KB. Chrome also names the main colour (`tint`), which shows until the picture is there. Chrome is [closed to the outside](../docs/SECURITY.md#covers-in-the-library-of-babel).

A PDF needs the PDF renderer of the [OCR engine](#scans). Without it, PDF files wait and other books continue.

**The pictures are derived files,** `data/covers/<SHA-256>-<width>.webp`. They do not count for the quota. They are deleted with the last item that has the file. If one gets lost, it is made again. A failure gets 3 attempts. A missing file, a missing browser or a full disk costs no attempt.

**A better method makes all covers again.** If you change how a cover is found or drawn, add 1 to `RECIPE` in `covers.py`. New books come first. The old cover stays until the new one is ready, also if the new attempt fails.

#### Covers from outside

Many scans and digital editions start with the title page. The owner decided on 28 December 2026 that the worker then finds the cover online, for all books and in future, but only the cover of exactly this edition. `cover_search.py` is the lane, with the table `cover_searches`.

1. **The edition** (`cover_find.py`). The ISBN of the entry and all others that are printed on the same imprint page, or only the printed ones. Open Library must have it under the title of the book. If it has no record of the ISBN, or another title for the ISBN of the entry, the picture must show the title of the book. A book without an ISBN needs an edition with the year and publisher of the entry, or, if the entry has none, with a year and publisher that are both printed on its imprint page. Articles, PDF files with fewer than 20 pages (for example the review of a book), and texts without an imprint have no edition and keep our jacket.
2. **The pictures.** Open Library by edition, the picture that a large bookshop shows for the ISBN, and, if these are not enough, the photograph of the copy in the Internet Archive.
3. **The choice** (`cover_choice.py`). The pictures are compared in the closed browser. Title pages, plain cloth and small pictures do not count. If two independent sources show the same cover, it is the cover. If they show different covers, for example of the hardback and the paperback, there is no cover: a wrong version is worse than none. Open Library and the Internet Archive count as one source.
4. **The words.** The [OCR engine](#scans) reads each chosen picture on this PC. A stand-in such as "cover coming soon" is refused. A picture that only one source has must show the title of the book, or its author if Open Library has the ISBN under this title. A picture that names another volume is refused. A picture that names an edition ("Expanded Edition") needs a proof in the book: the same edition, or the ISBN of the picture, on its first pages.
5. **Use.** The picture gets the same sizes as all covers. `covers.reason` starts with `found:` and names the source and the ISBN. The original stays in `data/cover-search/`, so a new file of the same book needs no new search.

**Chinese books.** Open Library and the bookshop have almost no Chinese editions. Thus the first source for a book with a Chinese title is the public catalogue of WeRead (`weread.py`). Its page for a book names the ISBN of the print. Only a page with exactly the ISBN of the entry counts, and the picture of the publisher there is the cover without a second source. A photo of the goods on white, for example with the discs of a textbook, is refused. If there is no such page, the search continues as above.

A search is made once. It is made again if title, authors, ISBN, year or publisher of the entry change, or if `RECIPE` in `cover_search.py` changes. The cover stays until the new answer is there, and goes if it is not sure any more. A source that refuses to answer is asked later: its silence does not count as "no picture", because it could have a different one. A book whose pages are [still being read](#full-text-of-a-scan) waits, unless the entry has an ISBN. A service that is away costs no attempt. Only the ISBN, or title and first author, leave the PC. `BABEL_COVER_SEARCH=0` sets it to off.

**A wrong cover.** An administrator selects **Remove cover** in the menu of the book. The book then has our jacket, for all members. Undo brings the cover back.

`BABEL_COVERS=0` in `.env` sets the feature to off. Covers that are made stay in use.

**API**

| Request | Answer |
|---|---|
| `file.cover` of an item | `width`, `height`, `tint` and `version` of its cover, or `null` |
| `GET /api/v2/items/<item>/cover/<160, 320, 640 or 1200>?v=<version>` | The picture, for each member who can download the file. With the correct version, the browser keeps it. Without it, the browser asks again each time |
| `PATCH /api/v2/items/<item>/cover` with `{"shown": false}` | An administrator rejects the cover. `true` takes this back |

### Queues

All queues are tables in SQLite, so a restart loses nothing. [Original pages](#original-pages) have a queue and rules of their own.

| Event | Result |
|---|---|
| A scan waits | Its job is parked, and books with text continue |
| One member adds many books | The member who was served least recently is next |
| The graphics card is in use, or the engine cannot start | The scan waits without losing an attempt. After 4 hours without an engine, all waiting scans continue without their text |
| A file breaks the engine | 3 attempts, then the file name supplies the details |
| The model service is busy or does not answer | New attempts after 1 and 5 minutes, then the local suggestion |
| The worker stops during a job | The next start takes the job again |

**Jobs at the same time** (Admin → Worker) is the number of books that the worker reads at the same time, from 1 to 4. Scans are always read one at a time.

The web server accepts 200 waiting connections. It checks two passwords at a time, because each check uses 64 MB of memory and a full processor core.

`GET /api/v2/admin/worker` shows the waiting scans in `scans`.

### Watchdog

`watchdog.py` keeps the reading of scans and the print of [original pages](#original-pages) going. The tasks in the background give a sign of life after each page, each download block and each printed part of a book. During a planned wait they give one each few seconds. Every 15 seconds the watchdog looks at them:

| State | Action |
|---|---|
| A task has ended without having finished | It is started again |
| No sign for 10 minutes | The engine or the print is stopped, so the task continues with the next attempt |
| No sign for 20 minutes | The worker ends with code 75. Its Windows task starts it again within 2 minutes, and the queues continue |
| The engine does not load in 60 seconds | It is started again, 3 times at most |
| All 3 starts fail | The model files are compared with their checksums, one time per start of the worker. Damaged files are downloaded again |

Windows gives scheduled tasks a very low priority for disk and memory, and their child processes inherit it. The engine then read its model 6 times slower on a quiet disk, and did not load in 90 seconds on a busy one. `give_normal_disk_access` gives the engine the normal priority.

## Cloudflare connector

- **Tunnel/DNS:** `library.a-v-a-n-t-g-a-r-d-e.com` is a proxied CNAME to the existing tunnel; ingress now targets `http://127.0.0.1:8750` (no Basic Auth). Config version 2 was applied 2026-12-21.
- **Email:** Worker `babel-mail` is deployed at `https://babel-mail.xiangyin-tom-gu.workers.dev/send` with a `send_email` binding. It sends from `The Library of Babel <noreply@a-v-a-n-t-g-a-r-d-e.com>`, reply-to `hello@a-v-a-n-t-g-a-r-d-e.com`, to arbitrary recipients via Cloudflare Email Sending. Authentication is a bearer token stored only in `secrets.env` and the Worker binding. A real delivery test to the operator returned a Cloudflare message id.
- `mail_connector.py` claims `email_outbox` rows, renders the neutral templates, POSTs to the Worker, retries transient failures with backoff, removes the secret links after send, and records provider ids. The admin page shows each message as it was sent, with `[link hidden]` in place of its secret link (`GET /api/v2/admin/outbox/<id>`). `BABEL_MAIL_TRANSPORT=cloudflare` is set in `.env`; setting it to `file` gives local previews under `data/mail-preview/`.
- **Turnstile is active.** With `BABEL_TURNSTILE_SITE_KEY` and `BABEL_TURNSTILE_SECRET_KEY` saved, public login, waiting-list and forgot-password forms render Cloudflare Turnstile and the server verifies tokens with `siteverify`. Direct loopback access on the library host is exempt so the operator can never be locked out. Tokens are single-use; widgets remount after a failed submit. Cloudflare Access for `/admin*` remains optional.

## How the pages stay up to date

`GET /api/v2/client-state` gives a page all that the signed-in person may see, and a `cursor`.
The page then asks `GET /api/v2/client-state?since=<cursor>`: every 2.5 s while the worker reads an item, or else every 10 s, and at once after each change.

- Nothing changed: `204`, without a body.
- Something changed: only the changed items (`items`), the ids that this person can no longer see (`gone`), and the changed sections (`changes`).
- The cursor belongs to another person, another role or an older server process: the full state again.

`library_feed.py` keeps the items in memory. SQLite's `data_version` tells it when any process wrote to the database, so the worker, the Reading Room sync and the Database page need no extra step.
`gone` names an item only if this page had it: the person could see it at the moment of the cursor, and can no longer see it. `test_babel_sync.py` checks this, also with random stories (`STORIES=200` for more of them).

Each write to the database makes the next poll read all items again: about 50 ms for 4,000 items. Do not write progress there that changes each second. Keep it in memory.

The client-side library search index (`user-library.ts`) uses metadata and the filename stem. It leaves out storage paths, collection folders, hashes, extensions and type labels, so a sparse record does not match every query for `PDF` or `Reading Room`.

With 2,500 items, an empty poll takes under 1 ms and sends nothing. Before, each poll took 112 ms and sent 4.2 MB.

### One file, one entry

A public book is one item for all members. A member who adds it to their vault gets a [reference](../docs/VAULT.md#kept-books), and no copy. The same file (SHA-256) can still be in the library several times, for example as private items of two members. Each person sees it once. The items have more fields for this, only if they say something:

| Field | Meaning |
|---|---|
| `keptAt` | This person keeps the public item in their vault, since this time. `meta` then has their own values for the fields that they changed. |
| `shownAs` | The item that stands for this file in the lists of this person: the own one, or else a kept one, or else the oldest public one. Lists and the search leave out each item with `shownAs`. |
| `readsAs` | The [reading name](../docs/READER.md#one-file-one-place) of the file, if it is not the id of the item |
| `found` | Own and kept items only: the names of the search results that lead to this item |

If an item appears or goes, these fields change on other items with the same file. Only the persons for whom they change get those items again. An item in the trash has no `shownAs` and no `found`.

## Files

| Path | Role |
|---|---|
| `server.py` | HTTP server, API, auth, waitlist, uploads, admin, legacy proxy |
| `upload_pieces.py` | Uploads that come in pieces |
| `vault.py`, `arrivals.py` | [The vault](../docs/VAULT.md): one function that stores each file, the references to public books, and the follower that brings found books |
| `editions.py` | Compares two editions of a file, so that [notes keep their pages](../docs/READER.md#a-new-edition-of-a-file) |
| `library_feed.py` | The items in memory, and what changed since a cursor |
| `reader_engine.py`, `reading_shelf.py`, `reader/` | [The reader](../docs/READER.md): its engine, the shelf of each member, and our modules in the reader page |
| `translator.py`, `translation_api.py`, `typefaces.py`, `translate_book/` | The [translation](../docs/TRANSLATION.md) in the reader |
| `xray.py`, `dynamic_xray/` | The [X-ray](../docs/XRAY.md) in the reader: the index of a book |
| `worker.py` | Local enrichment worker + DeepSeek adapter |
| `ocr_queue.py`, `ocr_engine.py`, `ocr_render.py` | Reading of [scans](#scans) |
| `format_lane.py`, `djvu_pages.py` | [Books in other forms](#books-in-other-forms) become EPUB or PDF |
| `box_lane.py`, `box_make.py`, `box_set.py`, `box_pdf.py` | [Sets of books](#sets-of-books) become single books |
| `cut_lane.py`, `page_cut.py` | [Two-page sheets](#two-page-sheets) become single pages |
| `remarkable.py`, `published.py`, `book_text.py` | [Books from a reMarkable](#books-from-a-remarkable) |
| `plain_title.py` | Titles without the leftovers of file names |
| `original_pages.py`, `pages_lane.py`, `epub_source.py`, `epub_print.py`, `closed_browser.py`, `press/` | The [original pages](#original-pages) of EPUB files |
| `covers.py`, `cover_lane.py`, `cover_make.py`, `cover_sense.py`, `cover_model.json`, `press/cover.js` | The [covers](#covers) from the files of the books |
| `imprint.py`, `catalogue.py`, `details.py` | [Imprint, online catalogues and automatic use](#what-happens-to-an-upload) |
| `watchdog.py` | [Restarts](#watchdog) what stops or hangs |
| `repository_lane.py`, `repository_sync.py`, `repository_copy.py`, `repository_extras.py`, `repository_commands.py`, `repositories.py`, `repository_api.py`, `repository_reader.py`, `repository_search.py`, `repository_text.py` | [The backup of the GitHub repositories](../docs/REPOSITORIES.md) |
| `beta.py` | Who sees a feature that is in a closed test |
| `reading_room_scans.py` | The one-time pass over the [scans in the Reading Room](#scans-in-the-reading-room) |
| `reading_room.py` | Metadata-only Reading Room import and naming recommendations |
| `reading_room_sync.py` | Google Drive folder monitor and download |
| `backlog.py` | [The backlog](#the-backlog): what is open in each entry, and retry for many |
| `intake.py` | [The intake](#the-intake): checks new files from Google Drive, and finds entries without details |
| `mail_connector.py` | Outbox → Cloudflare Email Worker connector |
| `admin_cli.py` | Host-only admin bootstrap / list users / purge expired |
| `logsetup.py` | Rotating, redacted log files for the three services |
| `schema.sql` | Final SQLite schema from design pack |
| `enrichment.schema.json` | Worker output schema |
| `worker-system-prompt.md` | Model system prompt |
| `.env` | Non-secret runtime config (public origin, ports, transport) |
| `secrets.env` | **Private** secure box: LLM + connector + optional Turnstile secrets |
| `frontend/` | Live React source adapted from final prototype; `dist-live/index.html` is what `server.py` serves |
| `data/` | Private runtime data: `user-library.sqlite3`, `vault/`, `backups/`, `mail-preview/`, `reader/` (the downloaded engine), `original-pages/` (printed PDF files), `covers/` (covers of the books), `page-texts/` (words for the search, for files that must not change), `uncut-originals/` (originals of cut files), `converted-originals/` (originals of files in other forms), `set-originals/` (originals of sets), `djvu/` (the DjVu decoder), `ADMIN-CREDENTIALS.txt` |
| `logs/` | Rotating service logs |

## Rebuild frontend

With the [go-live tool](../docs/GOING_LIVE.md) installed, page deploys are automatic and the served page is in the release folder. Until then:

**In the live folder this is a deploy:** `npm run build:live` replaces the page members are using. Agents build in a separate worktree; see the [root README](../README.md).

```powershell
cd babel\frontend
npm ci
npm run typecheck
npm run build:live
```

`npm run build:live` writes `babel/frontend/dist-live/index.html`. The server reads it from disk on each HTML request; no restart is needed for a frontend rebuild.

## Restart services

With the [go-live tool](../docs/GOING_LIVE.md) installed, services restart by themselves after a merge, and a restart by hand starts the pinned release. By hand:

Only when the owner asks for it, and after checking that nothing is in progress ([OPERATIONS.md](../docs/OPERATIONS.md)).

```powershell
foreach ($n in 'Babel Library Service','Babel Enrichment Worker','Babel Mail Connector') {
  Stop-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue
  Start-ScheduledTask  -TaskName $n
}
```

All three run at user logon. Logs (set up by `logsetup.py` at each service's start, added 2026-12-21): `logs/server.log`, `logs/worker.log`, `logs/mail.log` — each rotates at 2 MiB and keeps 5 older files. Each file captures the service's output, request lines and uncaught exceptions from any thread. Every line is redacted: URL query strings become `?…` (search words, tokens, file names), and Authorization/bearer values, `key=`/`token=`/`password=` values and key-shaped strings are masked. The scheduled tasks still start `python.exe` directly; no output redirection is needed. Override the folder with `BABEL_LOG_DIR`.

## Known scope notes

- The database studio screen in the live build is the design's browser-side SQLite/WASM studio (schema mirror seeded from the signed-in admin's API state). The authoritative SQLite file is `data/user-library.sqlite3`; server-side backup creation is wired to the real file. The studio's in-browser write mode is a local sandbox and does not modify the production DB; use the app's admin actions or a host-side SQLite tool for production writes.
- Cloudflare Access for `/admin*`, SMTP transport and TOTP are not enabled. Turnstile is enabled and enforced on public auth/waitlist forms. Email change verification and Studio server-side query endpoints from the full API contract are designed but not yet wired; all other listed features are live.
- Legacy catalogue search inside the member home depends on the old loopback service on `8743`; if that service is stopped, the new community library/upload features continue to work.

## Source Z live lookup (next-version integration)

Approved members search today's Source Z catalogue from the same single **Search** button as local results: pressing Search starts both lanes. Source Z results appear inside the existing Results panel as native result cards with the same layout rhythm as local records, distinguished by a translucent blue liquid-glass glow and a `ZLIB · Live record` chip. Each card carries its primary **Download** button (or `Open saved copy` when already fetched) on the front, and its title opens the metadata drawer; the confirmation sheet still explains the shared daily allowance before a live download starts. Live settings are librarian-only: **Admin → Source Z** shows flags, sign-in state, allowance, upstream version/health, cache stats and recent classified events, with **Check live source now** and **Clear live metadata cache**. Settings never travel through the member forwarder: the Babel server calls the current service host-locally with the local-admin header only after an admin-role check. Each member is forwarded as a stable opaque client id for per-member search limits and daily fetch caps; zlive jobs live in the existing job store and appear in the member's Downloads panel. Member-visible copy says **Source Z / ZLIB**, never the upstream service name. See `../docs/ZLIB_LIVE.md` §10 for the M1–M6 mapping and verification record.
