# ProQuest Ebook Central

Status: live since 1 January 2027, for all members. The owner decided this on that day.

ProQuest is the white stage of Copies. It searches the catalogue of the library whose login is saved, and it downloads the books that ProQuest gives as a free file.

## What a member sees

- **Download**, with the format and the size: ProQuest gives the complete file without a lock (`drmFree`), as PDF or EPUB.
- **Read online**: the publisher does not permit this. The button opens the reader of ProQuest, which can ask for the login of the library.
- **All / Downloadable**: the second list has only books to download. ProQuest makes this list, thus the pages are full.
- A download shows its size, its speed and the time that is left, as each other source does.

## Parts

- `proquest_client.py`: the web client. It uses only the Python standard library, and no browser.
- `proquest_live.py`: switches, cache, limits for each member, names of files.
- `proquest_cli.py`: `login`, `renew`, `status`, `search`, `detail` and `download` for the operator. Only `login` and `renew` use Chrome.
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

## Why the page copier is gone

The first version opened the reader in Chrome, turned each page and made a PDF from the pictures. It knew no size, thus it could show no time. A book of 457 pages used 10 GB of memory and stopped after 13 minutes. The file of ProQuest for this book has 21 MB and real text, and it came in 4 seconds.

The copier also made files of books that the publisher gives only for reading. The library does not do this now.

## Login

**ProQuest ends a session that nobody uses.** On 2 January 2027 a session was gone after less than two hours. The sign-in at the university stays longer. Thus the library renews the session itself: on the answer `UNAUTHORIZED` it runs `proquest_cli.py renew`, which opens ProQuest in a hidden Chrome with the saved cookies, and then it asks again. This takes some seconds. It occurs one time for all members who wait, and not again for two minutes.

If the university also wants a new sign-in, members read "ProQuest needs a new sign-in. Ask an admin." Then the operator must run `login`. This is the only manual step.

Install Playwright into the `.venv` of the live folder. `login` and `renew` need it, and the library runs `renew` with its own Python:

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
- `POST /api/jobs` with `{"mode": "proquest", "id": "6234902", "confirm": true}`. Without `confirm` the answer is `412`, for a book that is only for reading `403 read_only`.
- `GET` and `POST /api/admin/proquest`, `POST /api/admin/proquest/check` (asks ProQuest for the login), `POST /api/admin/proquest/clear-cache`. Babel has the same under `/api/v2/admin/proquest*`.

The switches are `search_enabled` and `downloads_enabled`. Both are on. They are in `proquest_live.json` in the data root, with the limits. Environment: `SWARMHOLLER_PROQUEST_FLAGS`, `SWARMHOLLER_PROQUEST_CACHE`, `SWARMHOLLER_PROQUEST_STAGE`, `SWARMHOLLER_PROQUEST_DATA`.

## Tests

- `test_proquest_client.py` has a small made-up ProQuest. The real client speaks to it, also in `test_proquest_live.py`, `test_proquest_api.py` and `test_proquest_cli.py`. Do not put a made-up client in its place: with one, the tests passed while each real call failed.
- `python tools\proquest_fixture_test.py` also tests `login` with Chrome.
- `test_proquest_client.mjs` tests the page's side.

Tests make their own files. Books, cookies and the name of the library stay out of this repository.
