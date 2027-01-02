# ProQuest Ebook Central

Status: live since 1 January 2027, for all members. The owner decided this on that day.

ProQuest is the white stage of Copies. It searches the catalogue of the library whose login is saved. A book with a free file downloads directly. A book for reading only is captured from the ProQuest reader in Chrome: page-image readers become a PDF, and EPUB readers are rebuilt as a reflowable EPUB.

## What a member sees

- **Download**, with the format and the size: ProQuest gives the complete file without a lock (`drmFree`), as PDF or EPUB.
- **Capture**: ProQuest gives only the reader. The library opens the reader in headless Chrome. A PDF page-image reader is written into a PDF; an EPUB reader is rebuilt from its decrypted chapters, styles and images into an EPUB. `Read online` stays available beside the capture action.
- **All / Downloadable**: the second list has only books to download. ProQuest makes this list, thus the pages are full.
- A download shows its size, its speed and the time that is left, as each other source does. The row of the book shows the same job: a bar with Cancel, then the file, or the reason and Try again.

## Parts

- `proquest_client.py`: the web client. It uses only the Python standard library, and no browser.
- `proquest_reader.py`: the Chrome reader walk and PDF writer for books for reading only.
- `proquest_epub.py`: the EPUB 3 package builder for books that open in the ProQuest EPUB reader.
- `proquest_live.py`: switches, cache, limits for each member, names of files.
- `proquest_cli.py`: `login`, `renew`, `status`, `search`, `detail`, `download` and `scrape` for the operator. `login`, `renew` and `scrape` use Chrome; `search`, `detail` and `download` use the plain client.
- `webapp.py`: `/api/live/proquest/*`, `/api/admin/proquest*` and the order of a download.
- `download_jobs.py`: the queue. ProQuest shares it with the live Z-Library source.
- `babel/frontend/src/library/proquest.ts`, `useProQuest.ts` and `ui/ProQuest.tsx`: the results.

## The calls

All addresses start with `https://ebookcentral.proquest.com/lib/<library-slug>/api/`. The pages of ProQuest use the same calls.

| Call | Use |
|---|---|
| `POST search` | Results with details, `fileSize`, `drmFree`, `readStatus` and `downloadStatus` |
| `GET download/document/<id>/status?drmFree=true` | Pages, size, formats and `drmFree` of one book |
| `POST download/document/<id>/submit` | Asks for the file |
| `GET download/document/<id>?format=pdf&drmFree=true` | The file |
| `GET session` | Tells if the login is good |

- Each search sends `bookStatusFilter: ownedAndSub`: only books that the library owns or has in a subscription. On 2 January 2027 this was the same list as without the filter, in five searches.
- `unLimitedPrintCopyDownloadFilter` gives the list of books to download. It was 411 of 2,753 books for one search.
- ProQuest does not send `Content-Length` with a file. The total comes from `fileSize`, which was 1 percent too large for one book.
- Without a login the answer is `{"error": "UNAUTHORIZED"}` with the status 200.
- Do not ask for a file with `Accept: application/json`. ProQuest refuses that.

**ProQuest writes into each file** which library made it, the date and the time. In a PDF this is on each page, and the metadata also have a session number. Do not remove these lines.

## Direct file first, reader capture fallback

The direct file is the default. It has a known size, real text, speed and time left, and the complete book arrives in seconds. The file API remains the first path for every book whose `access` is `download`.

When ProQuest gives no free file (`access: read`), the library falls back to the Chrome page walk. `proquest_live.py` starts `proquest_cli.py scrape` in a subprocess. The CLI opens the reader with the saved cookies in a fresh headless Chrome, switches EPUB to PDF, zooms four steps by default and walks from the first page to the last. Page images are ordered by their reader containers and written into a PDF at 262 DPI. The result is verified as `%PDF-` before the job publishes it.

Some read-only books open in ProQuest's EPUB reader instead of the PDF page reader. That reader has no `docImage.action` images: it renders paginated content inside an `epubjs` iframe, and the package files on the wire are encrypted. `proquest_reader.py` detects the `.epub-container` and `iframe[id^='epubjs-view']`, walks the whole reader, and reads the decrypted chapter DOM from the iframe. It fetches the decrypted stylesheets and images through the same reader session and rebuilds a standard EPUB 3 package: uncompressed `mimetype` first, `META-INF/container.xml`, `OEBPS/content.opf`, `OEBPS/nav.xhtml`, ordered spine chapters and all referenced resources. Package metadata is filled from the catalogue row and XHTML metadata; the final file is a real reflowable EPUB with chapters, CSS, images and navigation, not page screenshots. The capture records `capture_mode: "epub-rebuild"`, `extension: "epub"`, `chapters`, `resources`, `reader_total_pages` and `last_label`; it refuses to return a book unless it reaches the reader's final page with `end_reason: "next-disabled"`.

The PDF-reader fallback keeps the reader's page images and does not remove the ProQuest session and library marks. The EPUB-reader fallback keeps the chapter markup, styles and images and produces an importable EPUB. Both captures are slower than a direct file; the reader page count, chapter/resource counts and SHA-256 are recorded for verification. Large captures still need memory and can take minutes.

## Login

**ProQuest ends a session that nobody uses.** On 2 January 2027 a session was gone after less than two hours. The sign-in at the university stays longer. Thus the library renews the session itself: on the answer `UNAUTHORIZED` it runs `proquest_cli.py renew`, which opens ProQuest in a hidden Chrome with the saved cookies, and then it asks again. This takes some seconds. It occurs one time for all members who wait, and not again for two minutes.

If the university also wants a new sign-in, members read "ProQuest needs a new sign-in. Ask an admin." Then the operator must run `login`. This is the only manual step.

Install Playwright and Pillow into the `.venv` of the live folder. `login`, `renew` and `scrape` need them, and the library runs them with its own Python:

```powershell
.venv\Scripts\python.exe -m pip install -r tools\requirements-proquest.txt
```

The CLI prefers the installed Chrome. If Chrome is not available, install Playwright Chromium with `.venv\Scripts\python.exe -m playwright install chromium`.

Find the library slug in any reader URL:

```text
https://ebookcentral.proquest.com/lib/<library-slug>/reader.action?docID=...
```

For a proxy host, use the proxy URL and keep its `/lib/<library-slug>/` path. Example with a placeholder slug:

```powershell
.venv\Scripts\python.exe proquest_cli.py login --library <library-slug>
```

The command opens the installed Google Chrome in a normal browser window with a dedicated profile. Sign in through the institution's normal SSO/MFA. When the Ebook Central page is open, close that Chrome window. The CLI then verifies the saved session headlessly and records it. This is a normal Chrome window, not a Playwright-controlled page, so Summon links, popups and SSO redirects behave as they do in everyday browsing.

When the institution enters Ebook Central through Summon or another discovery layer, open the login window on that discovery search page and keep `--library` as the ProQuest slug:

```powershell
.venv\Scripts\python.exe proquest_cli.py login --library <library-slug> --entry-url "https://<institution>.summon.serialssolutions.com/#!/search?pn=1&ho=t&include.ft.matches=f&l=en&q=<query>"
```

Sign in through the institution's SSO in that window, open a Summon result and follow its full-text link to Ebook Central, then close the Chrome window. Verification still runs against `https://ebookcentral.proquest.com/lib/<library-slug>/`; the Summon URL is the entry page only. A deep Summon link with a long token can expire, so use the stable search URL instead.

The direct `--library` command is the preferred first attempt because Ebook Central itself redirects to the institutional login page. The Summon entry is the fallback for institutions whose Ebook Central access only works after a Summon handoff. If an older ProQuest Chrome window is still open, close it before running login again.

The login command writes:

- `<data-dir>/state.json` — library slug and base URL. No cookies or tokens.
- `<data-dir>/storage.json` — Playwright storage state, including cookies. Keep private.
- `<data-dir>/chrome-profile/` — persistent browser profile. Keep private.

The default data directory is `~/.swarmholler/proquest`. Override it with `SWARMHOLLER_PROQUEST_DATA` or `--data-dir`.

The profile is only for the operator. Do not copy it into the repository, a release folder or a member device. The library reads only `state.json` and the cookies in `storage.json`. It saves new cookies after an answer, but it does not write over a newer login.

Check the login:

```powershell
.venv\Scripts\python.exe proquest_cli.py status --verify
```

## CLI

```powershell
.venv\Scripts\python.exe proquest_cli.py search --query "writing handbook" --downloadable
.venv\Scripts\python.exe proquest_cli.py detail --id 6234902
.venv\Scripts\python.exe proquest_cli.py download --id 6234902 --out book.pdf
.venv\Scripts\python.exe proquest_cli.py scrape --id 6234902 --out capture.pdf --zoom-steps 4 --dpi 262
```

| Exit | Meaning |
|---:|---|
| 0 | Success |
| 2 | Wrong use |
| 3 | No login |
| 4 | Network |
| 5 | Fault of ProQuest or of the browser |
| 6 | Answer not readable |
| 7 | Too slow |
| 8 | Only for reading online |
| 9 | File not complete |
| 10 | File too large |
| 11 | Too many requests |
| 130 | Cancelled |

## Routes

- `GET /api/live/proquest/status`: the switches and if a login is saved. It does not ask ProQuest.
- `GET /api/live/proquest/search?q=<query>&page=<n>&downloadable=0|1&refresh=0|1`: `state` (`fresh`, `cached`, `stale`), `page_size`, `has_more`, `next_page`, `rows`, `notice`. Each row has `access` (`download`, `read`, `none`), `format` and `size` in bytes.
- `GET /api/live/proquest/book?id=<docID>`: the saved row.
- `GET /api/live/proquest/detail?id=<docID>`: asks ProQuest again and adds `pages`.
- `POST /api/jobs` with `{"mode": "proquest", "id": "6234902", "confirm": true}`. Without `confirm` the answer is `412`. A book with `access: read` is admitted and captured from the reader; a book with `access: none` answers `403 read_only`.
- `GET` and `POST /api/admin/proquest`, `POST /api/admin/proquest/check` (asks ProQuest for the login), `POST /api/admin/proquest/clear-cache`. Babel has the same under `/api/v2/admin/proquest*`.

The switches are `search_enabled` and `downloads_enabled`. Both are on. They are in `proquest_live.json` in the data root, with the limits. Environment: `SWARMHOLLER_PROQUEST_FLAGS`, `SWARMHOLLER_PROQUEST_CACHE`, `SWARMHOLLER_PROQUEST_STAGE`, `SWARMHOLLER_PROQUEST_DATA`.

## Tests

- `test_proquest_client.py` has a small made-up ProQuest. The real client speaks to it, also in `test_proquest_live.py`, `test_proquest_api.py` and `test_proquest_cli.py`. Do not put a made-up client in its place: with one, the tests passed while each real call failed.
- `python tools\proquest_fixture_test.py` also tests `login` with Chrome, direct download and the synthetic reader capture (six pages, 900×1350 image XObjects).
- `test_proquest_client.mjs` tests the page's side.

Tests make their own files. Books, cookies and the name of the library stay out of this repository.
