# ProQuest Ebook Central live source

Status: live since 1 January 2027, for all members. The owner decided this on that day.

## What this adds

A local, user-authenticated ProQuest Ebook Central source with a headless CLI and a live-source seam in the search engine.

- `proquest_cli.py` — persistent Chrome-profile CLI: `login`, `status`, `search`, `detail`, `download`.
- `proquest_live.py` — library adapter: flags, SQLite query/book cache, rate limits, status, admin check and verified PDF download.
- `webapp.py` — `/api/live/proquest/*`, `/api/admin/proquest*`, and job admission for `mode: "proquest"`.
- `download_jobs.py` — serial live queue path for `proquest`; reads the cached row, calls the adapter, validates the PDF and publishes it through the normal file-delivery path.
- `babel/server.py` — adds `proquest` to live job auditing/forwarding and proxies `/api/v2/admin/proquest*` to the local admin endpoints.
- `babel/frontend/src/library/proquest.ts` and `useProQuest.ts` — functional client for the search and queue routes.
- `babel/frontend/src/ui/ProQuest.tsx` — functional ProQuest result block rendered inside the Copies section during the `deep` stage.
- `section-filter.ts`, `useSections.ts`, `SectionFilter.tsx`, `SearchScreen.tsx`, `types.ts` and `live-adapter.ts` — add the persisted Copies three-stage mode (`off`, `on`, `deep`) and the `ProQuest` job label.
- `docs/COPIES_UXUI_HANDOVER.md` — the brief for the white glow, the signpost and the three-stage Copies chip, and what was made of it.
- `test_proquest_live.py` — adapter/cache/error tests with a fake CLI.
- `test_proquest_api.py` — HTTP, confirmation gate and job-to-ready-file tests.
- `tools/proquest_fixture_test.py` — end-to-end Playwright test against a local synthetic Ebook Central fixture, with its own synthetic page images.

## What was learned from the public surface

Ebook Central has no usable public search/download API for this integration. The search results are rendered behind institutional SSO. A browser session is required.

Useful public evidence:

- The Zotero ProQuest Ebook Central translator uses `.pub-list-item-description > a` for search rows, `detail.action?docID=...` and `reader.action?docID=...`, and `biblioExport.action?docID=...` for RIS metadata. This implementation uses the same URLs and RIS parser.
- The archived reader DOM exposes `#tool-viewlarger` / `.ga_reader_toolbar_zoom_in_btn` for zoom, `#tool-pager-prev`, `#tool-pager-next`, `#tool-current-page-loc`, `.ga_reader_toolbar_page_location_btn`, `#switchToPdfReaderBtn` and `.mainPageContainer_*` containers. The CLI uses those IDs but falls back to the same stable-boundary logic as the userscript.
- A headless Chrome request to a public library search URL redirects to the institution's SAML login. The CLI therefore launches a headed browser once for login and then uses the stored profile headlessly.

## Login is the only manual step

Install the optional CLI dependencies once, into the `.venv` of the live folder. The library service runs the CLI with its own Python, so another environment does not help:

```powershell
.venv\Scripts\python.exe -m pip install -r tools\requirements-proquest.txt
```

The CLI prefers the installed Chrome executable. If Chrome is not available, install Playwright Chromium with `.venv\Scripts\python.exe -m playwright install chromium`.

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

**The service does not open the profile.** Searches and downloads start a fresh headless browser with `storage.json`. The service runs without a signed-in Windows user, and Chrome can then not read a profile that it encrypted for that user. Only `login` uses the profile. Each successful call saves the session again, so it stays fresh.

The profile is only for the operator. Do not copy it into the repository, a release folder or a member device.

Verify without opening a visible browser:

```powershell
.venv\Scripts\python.exe proquest_cli.py status --verify
```

## CLI use

```powershell
.venv\Scripts\python.exe proquest_cli.py search --query "writing handbook" --page 1 --limit 10
.venv\Scripts\python.exe proquest_cli.py detail --id 6234902
.venv\Scripts\python.exe proquest_cli.py download --id 6234902 --out .\tmp\proquest-6234902.pdf --zoom-steps 4
```

`search` returns normalised rows with `doc_id`, title, authors, publisher, year, language, ISBNs, abstract, detail URL and reader URL. Metadata comes from `biblioExport.action` RIS when the headless session can read it.

`download` performs the complete reader capture:

1. Open `reader.action?docID=...` in the persisted session.
2. Switch from EPUB to PDF when `#switchToPdfReaderBtn` exists.
3. Click the reader zoom-in control `--zoom-steps` times. The default is four; the reader's own maximum may be lower.
4. Move to the first page using the disabled previous button or a stable no-op boundary.
5. Walk the pages slowly, waiting for each new page image to load and stop changing dimensions.
6. Keep seen images by `mainPageContainer_*` order so a virtualised reader does not lose earlier pages.
7. Read each page image as original JPEG/PNG bytes.
8. Build a PDF with one DCTDecode image per page, no canvas recompression. Non-JPEG pages are converted to JPEG at quality 95.
9. Use the page image's native pixel dimensions at `--dpi` (default 262). A 1956×3061 source page becomes approximately 537×841 pt, close to A4 height, at native pixel density.
10. Write the result atomically and return page count, image dimensions, byte size and SHA-256 in JSON.

The CLI exits with:

| Exit | Meaning |
|---:|---|
| 0 | Success |
| 2 | Usage error |
| 3 | Signed out or profile missing |
| 4 | Network error |
| 5 | Upstream or browser error |
| 6 | Unusable output |
| 7 | Timeout |
| 130 | Cancelled |

## Backend contract

### Member read routes

- `GET /api/live/proquest/status`
  - Returns `enabled`, `search_enabled`, `downloads_enabled`, `available` (`ready`, `off`, `signed_out`, `unavailable`), `signed_in`, `library`.
- `GET /api/live/proquest/search?q=<query>&page=<n>&refresh=0|1`
  - Returns `state` (`fresh`, `cached`, `stale`), `cached_at`, `q`, `page`, `page_size`, `has_more`, `next_page`, `rows`, `notice`.
  - Each row has `source: "proquest"`, `id`/`doc_id`, `uid` (`proquest:<doc_id>`), title, authors, author, publisher, year, language, ISBNs, abstract, `format: "pdf"` and URLs.
- `GET /api/live/proquest/book?id=<docID>`
  - Cached row only. No upstream call.
- `GET /api/live/proquest/detail?id=<docID>`
  - Refresh metadata through the CLI and update the cache.

### Job route

```json
{"mode": "proquest", "id": "6234902", "title": "Optional title", "confirm": true, "client": "<client id>"}
```

Without `confirm: true`, the API returns `412 confirm_required`. A valid job enters the serial live queue. `download_jobs.py` stages under `downloads/.proquest-staging/<job id>/`, calls the CLI, checks `%PDF-` and page count, publishes to `downloads/`, and then the normal `/api/jobs/<id>/file` Range delivery applies. Babel's `LIVE_MODES` includes `proquest`, so the request is offered to the member vault as an arrival.

### Admin routes (loopback)

- `GET /api/admin/proquest`
- `POST /api/admin/proquest` with any of `search_enabled`, `downloads_enabled`, `max_rows`, `zoom_steps`, `dpi`
- `POST /api/admin/proquest/check` — `status --verify` in headless Chrome; records an event.
- `POST /api/admin/proquest/clear-cache`

Babel exposes the same settings through `/api/v2/admin/proquest*`.

Both switches are on by default. Set them to false to take the source away from all members. The flags file is `proquest_live.json` in the data root. Environment overrides:

- `SWARMHOLLER_PROQUEST_FLAGS`
- `SWARMHOLLER_PROQUEST_CACHE`
- `SWARMHOLLER_PROQUEST_STAGE`
- `SWARMHOLLER_PROQUEST_DATA`
- `SWARMHOLLER_PROQUEST_BIN`

## Test evidence

Run the pure-Python tests from the worktree with the project environment:

```powershell
.venv\Scripts\python.exe -m unittest test_proquest_live test_proquest_api -v
```

They passed on the authoring machine:

- 8 adapter tests: defaults, disable, cached search, stale cache on signed-out error, book/detail cache, confirmation gate, PDF write, admin check, validation.
- 1 HTTP/job test: `/api/live/proquest/status`, search, 412 without confirm, 202 with confirm, worker-ready PDF and Range file response.
- 2 frontend client tests: row normalisation and ProQuest search/queue JSON requests (`node --test test_proquest_client.mjs`).
- `npm run typecheck` in `babel/frontend` passed with the new lane.
- `vite build --mode live --outDir <temp>` passed with the new lane (built outside the served folder).

Run the optional full browser fixture test in a separate environment that has `playwright`, `pillow` and `pypdf`:

```powershell
python tools\proquest_fixture_test.py
```

It passed on the authoring machine with headless Chrome against a local fixture:

- Login through a headed persistent profile, stored session replay in headless mode.
- Search rows parsed from the Zotero selector, RIS metadata joined, pagination detected.
- Detail refresh.
- Full reader walk from a roman-numeral start page through cover to six synthetic pages; zoom clicks; page-order retention; final PDF has 6 pages and 900×1350 image XObjects for every page.

## How the service calls the CLI

- `proquest_live.py` starts `proquest_cli.py` from its own release, with `--data-dir` **before** the command. It reads the login from the same folder that `login` writes.
- Searches take turns. A search that waits for 30 seconds answers `busy`, or shows its saved results.
- The status and a download do not wait for a search, and a search does not wait for a download.
- ProQuest shows 10 results on a page. `page_size` says this, also if `max_rows` is larger.
- `test_proquest_live.py` runs the real command line and gives each call of the adapter to the parser of the CLI. Keep these tests: a made-up runner accepted calls that the CLI refuses.

One real search on 1 January 2027 took 7 seconds. No real download was tried.

## Limits and next review points

- The full repository suite on the authoring machine passed five of six shards. One unrelated `test_babel_excerpts` assertion failed only inside the parallel shard and passed when run alone; no excerpt code was changed.
- Live Ebook Central paginates the search SPA with the `Next Page` control and updates its hash `pageNo`. The CLI advances by clicking the visible enabled control; it does not rely on a server query parameter named `page`. The fixture covers the same click path.
- Zoom-in clicks require the reader's zoom button. If a proxy omits it, set `zoom_steps` to zero and rely on the tier loaded at the current zoom; the CLI does not upscale.
- The CLI calls page images sequentially. Large books take time and the browser context is one Chrome instance; the adapter lets searches take turns.
- The browser still renders page images during the walk and the PDF stage holds the ordered image list in memory. The final production path should stream page bytes into the PDF writer.
- ProQuest results are functional inside the Copies lane. `on` shows Many Copies only; `deep` adds ProQuest and starts its search; `off` hides Copies. The stage persists under `swarmholler.copiesMode`. A change to `deep` after a search waits 0.8 seconds before it asks ProQuest, so that a press through to `off` does not start a browser. ProQuest cards offer Download plus Open on ProQuest. It does not add vault-specific Deed flows yet; `onQueued` hands the job to the existing Downloads flow.
- The ProQuest profile, storage state and downloaded PDFs must stay outside this public repository. Tests generate only synthetic pages in temporary directories.

## Suggested PR review order

1. `proquest_cli.py` — login/profile, search/RIS, reader walk, PDF writer.
2. `proquest_live.py` — adapter flags, cache and error mapping.
3. `download_jobs.py` / `webapp.py` / `babel/server.py` — mode and route seams.
4. `babel/frontend/src/library/proquest.ts`, `useProQuest.ts`, `ui/ProQuest.tsx`, and the section registries.
5. `test_proquest_live.py` / `test_proquest_api.py` / `tools/proquest_fixture_test.py`.
6. This document and `tools/requirements-proquest.txt`.
