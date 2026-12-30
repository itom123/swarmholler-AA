# Many Copies live source

Many Copies (`https://manycopies.org/`) is the second explicit live source beside Z-Library. It uses the same live seam: `/api/live/...` reads, job mode in `download_jobs.py`, member attribution in `babel/server.py`, arrivals and the existing file delivery path.

The source is off by default. Search and downloads are separate flags.

## Module layout

| File | Role |
|---|---|
| `manycopies_api.py` | Typed transport and parsers. One origin only. `summary`, `search(group, q, offset)`, `open_download(key)`. |
| `manycopies_live.py` | `Config`, `ManyCopiesCache` (SQLite WAL), `ManyCopiesLive`: flags, fresh/stale cache, single-flight, rate limits, circuit, key validation, verified download. |
| `webapp.py` | `/api/live/manycopies/{status,summary,search,book}`; `POST /api/jobs` mode `manycopies`; loopback admin routes. |
| `download_jobs.py` | `JobManager` mode `manycopies`: staging, verification, atomic publish, normal file delivery. |
| `babel/server.py` | Forwards `mode:"manycopies"` jobs, writes `live.fetch.request` and `.ready` audit rows, as for Source Z. Gives the librarian the two switches at `/api/v2/admin/manycopies`. |
| `babel/arrivals.py` | Accepts `manycopies:<kind>:<key>` as an arrival identity. |
| `babel/frontend/src/library/copies.ts`, `useManyCopies.ts` | Calls, and the state of one search. |
| `babel/frontend/src/ui/ManyCopies.tsx` | The section. `live-ui` receives a copy through `tools/shared_ui.py`. |

## Upstream contract observed on 2026-12-30

- `GET /find?group=summary` → archive counters.
- `GET /find?group=books|gutenberg|articles&q=<lowercased>&offset=<row offset>` → `{rows, more, booksAt, updated}`. Page size 20.
- Row fields: `kind`, `key`, `title`, `author`, `year`, `lang`, `format`, `bytes`, `doi`, `status`, `btih`.
- `GET /download/<url-encoded key>` → file bytes with `Content-Disposition`, `Content-Length` or `Content-Range`, `Accept-Ranges: bytes`.
- `GET /read/<url-encoded key>` → inline article PDF only.
- `GET /chapters/<key>` and `/scan/<key>/<page>` exist but are not used. Chapters can contain book text and are not cached or indexed.
- Gutenberg rows (`kind:"pg"`) have no file download. They are read on the Many Copies site.
- No detail endpoint, no ISBN, no MD5, no cover URLs in search rows.
- `robots.txt` disallows crawling. The integration never crawls, enumerates or prefetches. It sends one request per explicit search or download and caches the answer.

## HTTP routes

| Route | Notes |
|---|---|
| `GET /api/live/manycopies/status` | `enabled`, `downloads_enabled`, `available`, `groups`. No upstream call. |
| `GET /api/live/manycopies/summary?refresh=0` | Cache 600 s. `state`, `cached_at`, `summary`, `notice`. |
| `GET /api/live/manycopies/search?q=&group=books&offset=0&refresh=0` | Cache 300 s. Returns `state`, `cached_at`, `group`, `q`, `offset`, `next_offset`, `more`, `rows`, `notice`. |
| `GET /api/live/manycopies/book?kind=&key=` | Cached row only. Never calls upstream. |
| `POST /api/jobs` `{"mode":"manycopies","kind":"book\|article","key":"...","confirm":true}` | `202` with `job`; `412 confirm_required`; `403 disabled`; `400 invalid_key` / `unsupported_format`; `413 too_large`. |
| `GET /api/admin/manycopies` | Loopback only, with `X-Swarmholler-Admin: 1`. Returns flags, cache stats, circuit, events. |
| `POST /api/admin/manycopies` | Save flags. `downloads_enabled` requires `search_enabled`. |
| `POST /api/admin/manycopies/check` · `/clear-cache` | Refresh summary now; empty metadata cache. |

## Flags: `manycopies_live.json`

Defaults are all off where a flag is a switch. `search_enabled` and `downloads_enabled` default to `false`.

| Key | Default |
|---|---|
| `search_enabled` | `false` |
| `downloads_enabled` | `false` |
| `max_rows` | `20` |
| `cache_fresh_seconds` | `300` |
| `summary_fresh_seconds` | `600` |
| `timeout_seconds` | `15` |
| `max_download_bytes` | `2147483648` (2 GiB) |
| `per_client_searches_per_minute` | `12` |
| `per_client_searches_per_hour` | `240` |

Environment overrides: `SWARMHOLLER_MANYCOPIES_FLAGS`, `SWARMHOLLER_MANYCOPIES_CACHE`, `SWARMHOLLER_MANYCOPIES_STAGE`, `SWARMHOLLER_MANYCOPIES_URL`.

The librarian switches the source on in **Admin → Source Z**, or on the direct page behind the gear. The same from a terminal of the library PC:

```powershell
$headers = @{ 'X-Swarmholler-Admin' = '1' }
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8743/api/admin/manycopies -Headers $headers -ContentType 'application/json' -Body '{"search_enabled":true,"downloads_enabled":true}'
```

## Job mode `manycopies`

- Key validation: `book` → `^libgenrs:[a-z0-9_-]{1,32}:[0-9]{1,12}$`; `article` → `^PMC[0-9]{4,12}$`; `pg` is read-only and refused for download.
- Staging: `downloads/.manycopies-staging/<job id>/download.<ext>`.
- Limits: 2 active downloads. The two workers of the queue already keep this limit, so a second download of one member waits in the queue and does not fail.
- Verification: expected size from the row, else the response total; `Content-Range` total must agree with `bytes`; extension allowlist `epub|pdf|mobi|azw3|azw|fb2|djvu|txt`; magic bytes for PDF, EPUB, MOBI family, DjVu and TXT; SHA-256 and MD5 recorded.
- A partial transfer is never retried automatically. The job fails, and its stage folder is deleted.
- The file gets the name `<title> - <author>.<ext>`. If another edition has that name, the new file gets a number.
- A verified file goes through the normal `downloads/` publish and `/api/jobs/<id>/file` delivery. Babel offers the job to the member's arrivals; the vault path is unchanged.

## The section

- It has its own chip in the source bar and its own rail tab. It shows only if `search_enabled` is on; if not, the page asks only for the status.
- A search starts when the reader presses Search. It asks for Books. Gutenberg and Articles ask when the reader selects them. Typing sends nothing.
- A page that the reader saw stays in the browser until the next search or Refresh.
- Read, Add to vault and Download are the same buttons as for the other sources. A download costs nothing, so there is no question before it ([UI.md](UI.md#10-design-rules)).
- A Gutenberg text has no file. Its one button opens the text at Project Gutenberg, because the key is the number of the text there.
- An article gives authors, journal and date in one line. `creditsOf` splits it. If the line is only a citation, the authors stay empty.
- `library/useManyCopies.ts` must not start a search in an effect that only looks at "is on": when the glass is ready on a first visit, the page is hidden and shown again, and all effects run a second time.

## Tests

```powershell
.venv\Scripts\python.exe -m unittest test_manycopies_live -v
.venv\Scripts\python.exe tools\run_tests.py
cd live-ui; npm run typecheck
cd ..\babel\frontend; npm run typecheck
```

`test_manycopies_live.py` uses a fake upstream. It covers disabled flags, cache hit and stale fallback, bad groups and keys, verified download, size mismatch, Gutenberg refusal, size limit, missing file, HTTP routes, confirmation gate, job-to-ready file flow and the loopback admin gate. `test_babel_vault.py` covers the way into the vault, and `test_found_books.mjs` the rows.

## Current limits

- Search results have no local `verified` state yet; articles with a matching DOI become `catalogue`. Book local matching is future work because rows have no ISBN or MD5.
- No `/chapters` or `/scan` support. The UI links to Many Copies for Gutenberg texts and does not embed them.
