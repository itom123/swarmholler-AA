# Z-Library live lookup (Source Z) — design memo and binding contract

Real-name companion to the sanitised pack `incognito-zlib-handover-20261221/` (share only that pack externally; there the source is called **Source Z**). Written 2026-12-21. This file is the contract the backend, UI and docs are built against; change it first if the build must differ.

## 0. Decisions (pack defaults adopted unless stated)

| # | Decision |
|---|---|
| Scope | Integrate into the **current** service (`webapp.py`, `download_jobs.py`, `live-ui`). All live logic lives in the self-contained module `zlib_live.py` so the Library of Babel server (`babel/`) can reuse it later. |
| Upstream | `heartleo/zlib` CLI (MIT, external dependency), installed with winget: v0.0.17 at Phase 0, upgraded to **v0.0.18** on 2026-12-21 after the release contract check. Binary resolved from `SWARMHOLLER_ZLIB_BIN`, else `PATH`, else `%LOCALAPPDATA%\Microsoft\WinGet\Links\zlib.exe`. Non-interactive JSON commands only. The Library never handles a password: the operator runs `zlib login` in a terminal as the same Windows user the scheduled task runs as. Pin and update runbook: [UPSTREAMS.md](UPSTREAMS.md). |
| Trigger | Explicit only. "Search Z-Library live" action under local results and in the local empty state. Auto-fallback exists as a flag, default **off**. |
| Flags | `search_enabled`, `downloads_enabled`, `auto_fallback` in `zlib_live.json` (runtime, admin-editable). Code defaults are all **off**; the operator approved enabling search and downloads on 2026-12-21, so the deployed `zlib_live.json` turns both on after Phase 0 passes. |
| Covers | **None in this version** (operator decision 2026-12-21). No image fields are sent to the browser; no monogram either — rows are text only. |
| Detail | CLI has no detail command (v0.0.17). Detail drawer shows list fields only (Q1). |
| Provenance badges | `LIVE`, `LIVE · CACHED`, plus a separate local chip: `In your library` (verified local file / already fetched), `In local catalogue · no verified file` (strong-ID match without verified mapping), `Possible local edition` (weak match). Freshness is separate text: `just now`, `cached 2 h ago`, `may be stale`. |
| Reconciliation | Automatic local reuse only on a strong identifier (ISBN-13 normalised, or an already-fetched upstream id with a verified file) **plus** a verified local mapping that the existing local pipeline can download. The numeric part of `id:hash` matching the old snapshot (`zlib3`) is a *candidate only*. |
| Fetch | `--no-embed` always. One Source Z download at a time, run by a dedicated serial live lane in `download_jobs.py`: a request made while another download runs is **queued, never refused as busy** (changed 2026-12-22, see §11); confirmation dialog every time; no auto-retry of any ambiguous outcome; reuse an earlier verified fetch of the same `id:hash` without spending quota. A book that the Library of Babel has in any vault is taken from there ([VAULT.md](VAULT.md#one-download-for-all-members)): no quota, no live lane, no confirmation of the last download. |
| Quota | Admin sees exact remaining/limit when `quota_known` is true. Members see coarse text only: `Downloads available today`, `Today's live downloads are used up`, `Download allowance unknown`. Unknown quota → fetch allowed with an extra warning line in the confirmation. Default per-member rolling-day cap is `per_client_daily_downloads` **10**; librarians can change the default in Admin → Source Z and set per-member overrides (0–1000, `0` blocks live downloads) in Admin → Members. **Admin-role users are unlimited** (reported/displayed as `∞`, internal sentinel `-1`). Each member row shows only `Downloads used / limit used`; the tooltip/dialog shows remaining and the refresh time. The window is rolling per user: it refreshes **24 hours after that user's first still-active download**, not at midnight; `client_usage` / allowance responses carry `reset_at` for that moment. |
| Accounts | Optional multi-account pool (`zlib_accounts.py`, schema and runbook in [ZLIB_ACCOUNTS.md](ZLIB_ACCOUNTS.md)). Each slot has an isolated `ZLIB_DATA_DIR`; a download that receives a definitive server quota rejection (including the observed 5/10 early stop) or signed-out exit rotates to the next available slot inside the same job. Network errors and timeouts never rotate. With no pool file the original single-account behaviour is unchanged. |
| Rate limits | Live search per client: 6/min, 60/hour. Identical normalised query in flight → single-flight. Search runner concurrency 2. Exit 4 three times in 5 min → circuit open 120 s (cached results still served). One retry after 2 s for exit 1 on search only; none for download. |
| Admin gate | No accounts exist in this service, so admin routes are **loopback-only** (`127.0.0.1`/`::1` client). Members on the LAN never see account, quota numbers, version, paths or errors with hosts. |
| Logging | No raw query text at INFO (existing rule). Live events log query hash (SHA-256 prefix), result count, duration, exit class. |
| Articles | Books only (`--type` not passed; CLI default is books). |
| Torrents | None. A live fetch never creates manifests, seeds or infohashes. |

## 1. Module `zlib_live.py`

- `Config` — loads `zlib_live.json` (next to the app; created with defaults on first admin save), env overrides `SWARMHOLLER_ZLIB_BIN`, `SWARMHOLLER_ZLIB_CACHE` (default `zlib_live.db`), `SWARMHOLLER_ZLIB_STAGE` (default `downloads/.zlive-staging`).
- `Runner.run(args, timeout)` → `(exit_code, stdout_json|None, stderr_tail_redacted)`; arg arrays only, `shell=False`, `stdin=DEVNULL`, UTF-8 decode with `errors="replace"`, stdout and stderr read concurrently (no pipe deadlock), kill process tree on timeout. Timeouts: version/profile 20 s, doctor 45 s, search 30 s, download 20 min with a 120 s no-progress stall timer on stderr.
- Error taxonomy (by exit code, never by text): `ok`, `not_installed`, `usage` (2), `signed_out` (3), `network` (4), `upstream` (1), `timeout`, `cancelled` (130), `bad_output` (unparseable JSON), `disabled`, `rate_limited`, `circuit_open`, `quota_exhausted`, `busy` (the job worker could not take the slot within 60 s; requests never get it since 2026-12-22).
- Normaliser → `LiveBook` (see §3) tolerant of `authors` as string or list, `size` as number or text, `year` as text or int, missing fields → null. Unknown keys ignored. Book ids validated by `^[0-9]+:[A-Za-z0-9]+$` (refined after Phase 0) before any CLI call.
- Cache (`zlib_live.db`, SQLite WAL, busy_timeout 5 s): `live_books`, `live_queries`, `live_query_results`, `live_fetches`, `live_events`, FTS5 `live_books_fts` (title, authors, publisher). Disposable: deleting the file loses only metadata; fetched files stay in the job store.
- `search(q, page, exts, langs, client, refresh)` — cache first (fresh < 6 h; stale kept forever until cleared), CLI on miss/refresh, never erases cache on failure; returns rows + `state` + `cached_at`.
- `status(admin)` — member-safe or admin view (§2).
- `reconcile(book)` — ISBN / previous-fetch / zlib3 candidate lookup through existing read-only catalog modules; never writes to them.

## 2. HTTP API (JSON; same edge checks as existing routes)

### `GET /api/live/status`
Member view: `{"search_enabled":bool,"downloads_enabled":bool,"available":"ready"|"off"|"signed_out"|"unavailable","quota":"available"|"exhausted"|"unknown","admin":bool,"download_active":bool,"download_waiting":int}` (+ `allowance` when a client id is sent). `admin` is true only for loopback clients (the UI then shows the admin link). A running download is reported as `download_active:true`, never as `available:"busy"` (hosts before 2026-12-22 sent `busy`; the Babel UI treats it as ready). `download_waiting` counts live jobs queued behind it.

### `GET /api/live/search?q=&page=1&ext=epub&ext=pdf&lang=english&refresh=0`
`200 {"state":"fresh"|"cached"|"stale","cached_at":iso|null,"page":1,"total_pages":n,"rows":[LiveRow…],"notice":null|code}`. On upstream failure with cache present: `200` with `state:"stale"` and `notice:"network"|"signed_out"|…`. Without cache: `503 {"error":{"code":taxonomy,"message":member-safe text}}`. Rate limited: `429` with `retry_after`. Disabled: `403 {"error":{"code":"disabled"}}`.

`LiveRow` = `LiveBook` + `{"local": {"state":"verified"|"catalogue"|"possible"|"none","md5":str|null,"source_id":str|null,"job_id":str|null}}`. When `state` is `verified`, the row carries the existing local action (`source_id`/`md5`) so the UI reuses the normal local download path.

### `GET /api/live/book?id=<id:hash>`
Cached `LiveRow` (404 if never seen). No upstream call (no detail command).

### `POST /api/jobs` with `{"mode":"zlive","id":"<id:hash>","confirm":true}`
Creates or reuses a job. A download already running is not an error: the job is queued in the serial live lane and starts when the slot frees. The member's queued live jobs count against `client_cap`. Errors: `403 disabled`, `429 quota_exhausted`/`client_cap`, `400 invalid_id`, `412 confirm_required`. Reuse of a verified earlier fetch returns that job (`"reused":true`). Job rows show `mode:"zlive"`, title from cache, normal statuses.

### Admin (loopback only; 403 otherwise)
- `GET /api/admin/live` → flags, `version`, `binary_found`, `signed_in`, `last_doctor` summary (count of working domains, checked_at — no domain names), quota `{known, remaining, limit}`, cache stats (books, queries, size_bytes), circuit state, last 20 events (no raw queries).
- `POST /api/admin/live` `{"search_enabled"?, "downloads_enabled"?, "auto_fallback"?, "per_client_daily_downloads"?}` → saved flags. Turning downloads on requires `search_enabled`.
- `POST /api/admin/live/check` → runs version + profile + doctor now.
- `POST /api/admin/live/clear-cache` → empties metadata tables (keeps `live_fetches`).

## 3. `LiveBook`

`{"id":"<id:hash>","title":str,"authors":[str],"publisher":str|null,"year":int|null,"language":str|null,"extension":str|null,"size_bytes":int|null,"size_text":str|null,"rating":number|null,"isbns":[str],"first_seen":iso,"last_seen":iso}`. No image URLs.

## 4. Job mode `zlive` (in `download_jobs.py`)

`queued → resolving (checks: flags, quota via profile, disk space, single slot) → downloading (CLI, progress from stderr when parseable) → verifying (path inside unique stage dir, size > 0 and ≤ max 2 GiB, extension allowlist epub/pdf/mobi/azw3/fb2/djvu/txt with magic-byte check, SHA-256) → converting (MOBI, AZW, AZW3 and FB2 to EPUB, DjVu to PDF, with `ebook_convert`, as other modes) → ready (atomic publish via fsutil)`. Failures: `failed` with `fail_stage`; an interrupted download (timeout, crash, service restart mid-flight) ends as `failed` with error `"Outcome uncertain — not retried automatically"` and the stage dir is quarantined for inspection, never retried. Startup reconciliation applies the same rule to `zlive` jobs found running.

## 5. UI (`live-ui`)

- Local search page unchanged. Below results (and inside the local empty state) a "Search Z-Library live" action, shown only when `search_enabled`.
- Live panel (separate plain panel titled "Z-Library live"): header with count, page, freshness and Refresh (in the Babel page since 2026-12-22: the lane shows its page range and `Page n of N`, flips pages with its own arrows after its cards instead of "Load more", and Refresh is one button in the Results header for both groups; see `reports/ui-ux-source-z-changes-20261221.md` §24); rows text-only (title, authors, year · publisher, language, format, size, local chip, badge); Load more; every state from the pack §4.
- Detail drawer: list fields, provenance explanation, primary action by state (`Open local copy` / `Get from Z-Library` / disabled reason).
- Confirmation dialog: title, format, size, "Uses one of today's live downloads from the library's account", unknown-quota warning.
- Downloads panel: `zlive` job rows labelled "Z-Library live" with the normal progress/ready handling.
- First-use notice (dismissable, localStorage): "Live search sends your words to Z-Library through the library's account and keeps a copy of results on this computer."
- Admin page (loopback only, reached from a small "Live source settings" link): flags, sign-in state with the terminal instructions, quota, version, cache stats, Check now, Clear cache, recent events.

## 6. Phase 0 (needs the operator's sign-in)

1. `zlib login` done by the operator in a terminal (same Windows user as the scheduled task).
2. Capture redacted shapes: `profile --json` (keys and types only), `search … --json --count 3`, `doctor --json`.
3. Adjust the normaliser and id regex to the captured shapes; record them (keys/types only) in the sanitised pack.
4. One operator-approved test download of a public-domain title with `--no-embed` into a scratch dir: confirms file naming, JSON, quota decrement.
5. Then enable flags.

## 7. Phase 0 results (2026-12-21, operator signed in, CLI v0.0.17)

- **Search** `--json`: `{"books":[{"id","hash","url","cover","name","authors":[str],"publisher","year","language","extension","size","rating","quality","download_url"}],"page":int,"total_pages":int}`. Every scalar is a string (`year` "2010", `size` "398 KB", `rating` "5.0"). Id = digits `:` lowercase hex → regex `^[0-9]{1,12}:[0-9a-f]{4,64}$`. No ISBN in list results. `url`, `cover`, `download_url` are dropped by the normaliser (never cached, never sent to browsers). Default `--count` is 50; the Library asks for 25. Search needs sign-in (exit 3 otherwise).
- **Profile** `--json`: `daily_allowed` (limit), `daily_amount` (used today), `daily_remaining`, `quota_known`, plus personal fields (`id`, `name`, `email`, `premium`, `confirmed`) that are never read into the Library.
- **Doctor** `--json`: list of `{domain, status, http_status, final_url}`; 9 entries reachable from this PC.
- **Download** (one approved public-domain test, `--no-embed`): exit 0 in about 1 s; stdout `{"id","name","path","size":int}`; file written directly inside `--dir` as `<title> (<author>).<ext>`; size equals bytes on disk; stderr progress `NN% (x MB / y MB)` separated by carriage returns. Quota went 10 → 9 remaining (`daily_amount` 0 → 1).
- Still unverified: whether failed/cancelled downloads consume quota; concurrent downloads on one account; quota reset time. Design stays conservative (single slot, no auto-retry).
- Consequence for reconciliation: list rows carry no ISBN, so the strong-ID path for a list row is "same `id:hash` fetched and verified before". ISBN-based local matches can only come from a fetched file's metadata.

## 8. Rollout record (2026-12-21)

- Tests: `test_zlib_live` 21/21 (fake CLI with the Phase 0 shapes), `test_webapp` 30/30, `test_hardening` 9/9, `test_ingestion_durability` 10/10, `test_deploy_ui` 16/16, `test_retrieval` 7/7, `test_ebook_convert` 3/3; `node --test test_live_adapter.mjs` 8/8.
- Two contract bugs found in review and fixed before rollout: `/api/live/status` never reported `admin` for loopback clients; sign-in state read as "signed out" after every restart until a profile call. Job titles now come from the live cache.
- Flags written to `zlib_live.json` (search and downloads on, operator-approved). Service restarted twice through the scheduled task with an idle queue; UI deployed with `tools/deploy_ui.py` (row in `ui-deployments.md`).
- Live checks through the real service: search returned 20 rows (page 1 of 25) fresh, then cached; no upstream URLs in responses; a `zlive` job for a public-domain EPUB went queued → resolving → ready, served 407,595 bytes as a valid EPUB with a clean Content-Disposition; a second request from another client reused it without a CLI call; unconfirmed request → 412; admin view: signed in, quota known 9/10, CLI v0.0.17. Headless browser on the deployed page: live action, results panel, detail dialog, no console errors.
- Observed: re-downloading a book already downloaded that day did not consume another download.

## 9. What to change — real-name companion to the pack's WHAT-TO-CHANGE.md

The sanitised pack's `incognito-zlib-handover-20261221/WHAT-TO-CHANGE.md` lists the changes in placeholder terms. This section maps them to this repository (2026-12-21).

| Placeholder | Real value |
|---|---|
| `<LEGACY_SERVICE_ORIGIN>` | `http://127.0.0.1:8743` (scheduled task "Swarmholler Library (loopback 8743)"); `BABEL_LEGACY_ORIGIN` in `babel/.env` |
| `<ADMIN_LOCAL_HEADER>` | `X-Swarmholler-Admin: 1` (checked by `webapp.Handler._is_live_admin_client`) |
| `<CLIENT_ID_HEADER>` | `X-Swarmholler-Client` (also accepted as `client` query/body field) |
| `<UPSTREAM_CLI_BIN>` | `%LOCALAPPDATA%\Microsoft\WinGet\Links\zlib.exe` (override `SWARMHOLLER_ZLIB_BIN`) |
| `<LIVE_CACHE_DB>` | `zlib_live.db` (flags in `zlib_live.json`) |
| `<JOB_STORE>` | `swarmholler-jobs.db` via `download_jobs.JobManager`, mode `zlive` |

Already changed in this repo (uncommitted on `review-implementation-20261221`): `zlib_live.py` (new), `webapp.py`, `download_jobs.py`, `test_zlib_live.py` (new), `live-ui/src/**` (live lane, adapter, settings page), `test_live_adapter.mjs`, `docs/{OPERATIONS,ARCHITECTURE,SECURITY,ZLIB_LIVE}.md`, `.gitignore`, deployed `index.html`.

Changes for the Library of Babel server (`babel/server.py`, owned by the Babel session):

- **M1** `Handler.handle_legacy` forwards every `/api/*` path for any signed-in member. Add a refusal for `path.startswith("/api/admin/live")` before forwarding, and never add `X-Swarmholler-Admin` to forwarded headers. Its header allowlist (`Content-Type, Accept, Range, Cookie, X-Client-Token`) currently drops `X-Swarmholler-Admin`, which is what the service-side gate relies on today.
- **M2** Restrict `/api/live/*` and `POST /api/jobs` with `mode: "zlive"` to active approved members (`require_user` already gates the forwarder; keep visitors out). Put the settings into the Babel admin console (admin role) by calling `zlib_live` natively or by a server-side request to `http://127.0.0.1:8743/api/admin/live*` that sets `X-Swarmholler-Admin: 1` itself.
- **M3** Add `X-Swarmholler-Client: <keyed hash of the member id>` to forwarded live requests (and set `client` in the zlive fetch body) so per-client rate limits and the daily per-client cap apply per member; today all Babel members share the `127.0.0.1` bucket.
- **M4–M6** Babel frontend live lane (copy and screens in the pack), Babel audit actions (`live.fetch.*`, `live.settings.update`, `live.cache.clear`), and zlive jobs in the member Downloads view through the forwarder (Range already forwarded).

Verification commands: `.venv\Scripts\python.exe -m unittest test_zlib_live test_webapp` (one at a time on this PC), then the member/admin/visitor checks in the pack's §6 against `http://127.0.0.1:8750`.

## 10. Next-version Library (`babel/`) integration — implemented 2026-12-21

The handover's `WHAT-TO-CHANGE.md` M1–M6 are now implemented in `babel/server.py`, the Babel live frontend bundle and the admin console.

| Item | Implementation |
|---|---|
| M1 | `Handler.handle_legacy` refuses `/api/admin/live` and `/api/admin/live/*` with `403` before forwarding and never copies `X-Swarmholler-Admin` from a member request. |
| M2 | `/api/live/*` and `/api/jobs` remain behind `require_user` (active approved members only). Live settings are exposed to the admin console through `/api/v2/admin/live` (GET/POST), `/api/v2/admin/live/check` and `/api/v2/admin/live/clear-cache`; `require_admin` gates them and the server alone adds `X-Swarmholler-Admin: 1` on the host-local call. |
| M3 | `legacy_client_id(user)` derives a stable opaque `babel-<40 hex>` id with HMAC-SHA-256 from the member database id and a per-install key at `data/.legacy-client.key`. Forwarded `/api/live/*` and `/api/jobs` requests carry it as `X-Swarmholler-Client`; `/api/jobs` GET/DELETE query and POST JSON `client` are rewritten to it. Rate limits and the per-client daily fetch cap are therefore per member. |
| M4 | Member search page integrates Source Z as **native result cards inside the existing Results panel**, above local records (`babel/frontend/src/ui/LiveZ.tsx` via `Results.liveSlot`, `library/useLiveZ.ts`, `library/live-api.ts`, `library/live-copy.ts`, `live-z.css`): same `.rec/.recs/.chips/.acts` anatomy and side action slot as local D1–D5 cards, with a **blue liquid-glass skin** (translucent blue gradient, glow, blue ZLIB source chip `ZLIB · Live record`, blue glowing **Download** button). No separate opaque white panel. **One Search button:** `App.onSearch` starts local search and live lookup together; there is no separate “search live” action. Download is on the front of every live card and in the detail drawer; user-visible wording is **Download** (confirm dialog still appears for quota safety), never “Get from live catalogue” or “Fetch”. Privacy notice, provenance chips, detail drawer, cached/stale/error states retained. No covers. |
| M5 | `audit_log` allows and records `live.fetch.request` (accepted zlive POST), `live.fetch.ready` / `live.fetch.failed` (first observation while the member polls `/api/jobs`, or by the follower of the [vault](VAULT.md)), `live.settings.update` (admin POST, keys only) and `live.cache.clear`. `init_db` rebuilds the CHECK constraint on existing databases in place, preserving rows; backup `babel/data/backups/pre-live-integration-20261221-205832.sqlite3` taken first. |
| M6 | zlive jobs belong to the member's opaque client id and appear in the existing Downloads polling, except the jobs that only the [vault](VAULT.md) started; `mapJob` labels mode `Source Z live`. Ready files are served through the existing forwarded `/api/jobs/<id>/file` range endpoint. |

Also done (SHOULD): exact quota only in the admin console; member status carries the coarse quota already provided by the current service; admin tab `Source Z` in `views/admin/LiveAdmin.tsx` shows flags, sign-in, version, doctor, quota, cache, circuit, recent classified events, Check now and Clear cache.

Verification:

- New `test_babel_live.py`: 14/14 pass against a synthetic loopback legacy service and temporary Babel DB, covering visitor 401, member forwarding identity, spoofed headers ignored, member 403 on settings, admin server-side header, settings audit, ready/failed audit once, CSRF.
- Real running services: member `GET /api/live/status` via `:8750` returned `200` with `admin:false, search_enabled:true, downloads_enabled:true, available:ready`; member `GET /api/admin/live` and `/api/v2/admin/live` `403`; admin `GET /api/v2/admin/live` returned real status (`signed_in:true`, quota 9/10); `GET /api/jobs` `200`. Temporary verification sessions were deleted afterwards.
- Frontend `npm run typecheck` and `npm run build:live` pass; served page contains the Source Z lane and CSS. Audit migration tested on a DB copy and confirmed live (rows preserved, new actions accepted).

## 11. "The live catalogue is busy" — fix of 2026-12-22

Incident, root cause, verification and rollout: [reports/live-busy-incident-20261222.md](../reports/live-busy-incident-20261222.md).

- **Cause.** `/api/live/status` reported `available:"busy"` to every member whenever any one live download was running. The Babel page read status once on load and once right after a queue, then never again, and `gateReason` turned any non-`ready` value into a disabled Download button plus the busy text on every card. A member who started an 8-second download therefore saw every card locked, and **Try again** only re-ran the search, not the status read, so it could not clear.
- **Backend.** One slot still guards the upstream, but it is owned by a job id (`acquire_download_slot(owner, wait=, should_stop=)`, `release_download_slot(owner)`), so a job can only release its own slot; every exit path of a `zlive` job releases it in `finally` (a cancelled job used to leak it until restart); a slot held past `download_timeout + 300 s` is reclaimed and logged as `slot_reclaimed`. `zlive` jobs run on their own one-thread lane (`swarmholler-live-0`), so they queue FIFO, never fail each other with `busy` (a second queued job used to fail *and* free the first job's slot), and never occupy the two transfer workers. `POST /api/jobs` no longer refuses with `409 busy`; queued jobs count toward `client_cap` via `pending`.
- **Babel UI.** A running download never disables Download. Status is re-read on every search, Refresh / Try again, tab focus (15 s minimum gap), every 60 s while the lane is open, and 8 s after a queue. Library-wide reasons (downloads off, sign-in needed, allowance used up) are shown once in the lane; cards print only their own reason (ZIP). The confirmation says "Another live download is running. Yours starts automatically right after it." Against an older host that still answers `409 busy`, the dialog retries every 3 s (up to 6 times); this is safe because `busy` is returned before anything is downloaded.
