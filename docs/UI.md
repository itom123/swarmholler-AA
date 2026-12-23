# UI — build, deploy, rollback and checks

> **With the go-live tool installed**, the service serves `swarmholler-release/pages/library/index.html` and page deploys are automatic. `tools\deploy_ui.py` then changes only the tracked page of a fresh clone. See [GOING_LIVE.md](GOING_LIVE.md).

The page the service serves is `<repo>/index.html`. The server re-checks the file on every `GET /`
(`webapp.py`: `Application.page_asset()` caches by `(st_mtime_ns, st_size)` and `Handler._send_page`
serves it with ETag/gzip), so an atomic replace changes the key and takes effect at once; no restart is
needed. Its source is `live-ui/`. This document is the operator procedure for getting a build from
`live-ui/` to that file, and for getting back.

> **Rollback warning.** Never roll back with `git checkout -- index.html`, `git stash`, `git restore` or
> `git clean`: HEAD holds an obsolete 16,937-byte page that predates the job queue, and those commands
> would put it live instantly (or delete the only copy of the UI source). Roll back only with
> `python tools\deploy_ui.py --rollback`, which restores the newest saved release from
> `live-ui/releases/`.

## 1. Layout

| Path | Role | In git |
|---|---|---|
| `live-ui/src/**`, `live-ui/index.html`, `live-ui/vite.config.ts`, `live-ui/package*.json` | page source and build config | untracked (ignored: `node_modules`, `dist-live`, `dist-proto`) |
| `live-ui/dist-live/index.html` | live build, single self-contained page; the only file the deploy gate accepts | ignored |
| `live-ui/dist-proto/index.html` | design prototype (simulated service, sample data, "Prototype controls") | ignored |
| `live-ui/releases/index.<UTC time>.html` | backups written by `tools/deploy_ui.py` (newest 10 kept) | ignored (`live-ui/releases/` in root `.gitignore`) |
| `live-ui/legacy-index.html` | pre-Liquid-Glass page; manual last resort, never used automatically | untracked |
| `index.html` (root) | the live page; replaced only by `tools/deploy_ui.py` | tracked |

`live-ui/index.html` carries `data-build="%MODE%"` on its `<html>` element. Vite substitutes the build
mode, so the live build has `data-build="live"` and the prototype build `data-build="production"`.
The deploy gate refuses anything but `data-build="live"`.

## 2. Build

From `live-ui/` (Node ≥ 22.12, npm ≥ 10; local Node is v26):

```powershell
npm ci                 # reproducible install from package-lock.json (not npm install)
npm run build:live     # runs `npm run typecheck` first, then `vite build --mode live`
```

| Script | What it does | Writes |
|---|---|---|
| `npm run typecheck` | `tsc --noEmit -p tsconfig.json` | nothing |
| `npm run build:live` | typecheck, then live build | `dist-live/index.html` only |
| `npm run build` | live build without the typecheck step (same output) | `dist-live/index.html` only |
| `npm run build:proto` | prototype build | `dist-proto/index.html` only |

No build writes outside `live-ui/`. The root `index.html` changes only through the deploy script.

## 3. Gate

The gate is the same whether run alone or as the first step of a deploy:

```powershell
python tools\deploy_ui.py --check
```

It reads `live-ui/dist-live/index.html` and refuses unless **all** of these hold:

- the `<html>` element in the first 4,096 characters carries `data-build="live"`;
- the bundle contains `/api/jobs`;
- the bundle contains `swarmholler.client`;
- the bundle contains none of `Sample record`, `Contributor A`, `checksum-00`, `Prototype controls`.

`--check` prints `gate ok  <sha256>  <path>` and exits 0, or prints `REFUSED` with every reason and exits 2.
It changes nothing. `dist-proto/index.html` always fails the gate (wrong `data-build`, prototype markers).

## 4. Deploy

From the repository root:

```powershell
python tools\deploy_ui.py
```

What the script does, in order:

1. **Gate** the build (section 3). A refusal exits 2 before anything is touched.
2. **Back up** the current root `index.html` to `live-ui/releases/index.<YYYYMMDDTHHMMSS.ffffffZ>.html`
   (UTC, microsecond, sortable), fsync it, and verify its SHA-256. Only the newest 10 releases are kept;
   older ones are deleted after a successful swap.
3. **Swap atomically**: write `index.html.new` beside the root file, fsync, then `os.replace()` it over
   `index.html` (one rename on the same volume; on Windows a short retry covers a reader holding the
   file). A request arriving during the swap gets either the whole old page or the whole new one, never
   a truncated file. If the replace still fails, the old page is untouched and `index.html.new` is
   removed; the backup remains in `releases/`.
4. **Verify** the root file's SHA-256 equals the build's.
5. **Record**: print the old and new SHA-256 and append one row to `docs/ui-deployments.md`
   (`| UTC time | Action | SHA-256 before | SHA-256 after | Release backup |`).

Expected output:

```text
deployed <repo>\live-ui\dist-live\index.html (1098607 bytes)
backup   index.20261221T110000.123456Z.html
old  <sha256 of the previous root page>
new  <sha256 of the build>
page <repo>\index.html
```

Exit codes: 0 success; 2 gate refusal (nothing changed); 1 any later failure (message says what state the
files are in). `--dist`, `--target`, `--releases` and `--log` override the default paths (used by
`test_deploy_ui.py`; not needed in normal operation).

After a deploy, confirm what is being served (read-only; does not restart or change anything):

```powershell
(Get-FileHash index.html -Algorithm SHA256).Hash
(Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8743/ -Headers @{Host='127.0.0.1:8743'}).Content | Out-Null
```

The served page's bytes equal the root file's; compare the root hash with the `new` line printed above.

## 5. Rollback

```powershell
python tools\deploy_ui.py --rollback
```

- Restores the **newest** file in `live-ui/releases/` (highest name in time order) over the root
  `index.html` using the same staging + `os.replace()` + hash verification.
- The release file is kept, so a repeated `--rollback` restores the same page (idempotent). To go further
  back, restore an older `releases/index.*.html` by hand with the same replace-by-rename rule, or redeploy
  a known-good build.
- Refuses (exit 1, nothing changed) when `releases/` is empty or the candidate is not an HTML page or
  contains prototype markers.
- Every rollback appends a `rollback` row to `docs/ui-deployments.md` with before/after hashes and the
  release file used.

`live-ui/legacy-index.html` is the manual last resort if `releases/` is empty. It has no `data-build`
marker and predates the job queue; it is not used by the script.

## 6. What the live page does (WP-10c summary)

| Area | Behaviour | Where |
|---|---|---|
| Programmatic search | Source switch, Try chip and the failure panel's "Try again" bump `press`; `SearchBar` passes `press` as `key` on `GlassActionButton` so each press lands on a fresh idle button; `App` clicks it on the next tick and retries for up to ~0.5 s if the button is not mounted yet. | `App.tsx`, `ui/SearchArea.tsx`, `ui/Results.tsx` |
| Failed page turn | Keeps the current page on screen (only `paging` resets) and shows a toast with the error. | `library/useLibrary.ts`, `App.tsx` |
| Polling | Single in-flight chain with a "run again" bit; first poll and every 10th successful poll (and every return to a visible tab) are full listings; others send `since=<cursor>`. Every job fetch has an 8 s timeout (`AbortSignal.timeout`, with an AbortController fallback). Failures back off 700 ms × 2ⁿ up to 15 s. While `document.hidden`, the timer is cleared and no poll runs; on `visibilitychange` to visible one full poll runs at once. | `useLibrary.ts`, `live-adapter.ts` |
| Incremental merge | Changed jobs from `{jobs, cursor}` are merged into a `Map` by id and re-sorted active-first then newest `updated_at`, top 14. An incremental page of 14 rows is re-read as a full listing. A full listing replaces the map, so jobs cleared or deleted elsewhere disappear. Clear resets the cursor. | `live-adapter.ts` |
| `/api/info` | Read once at load inside `sources()` (8 s timeout); `jobs()` no longer refetches it. | `live-adapter.ts` |
| Pending handoffs | `localStorage["swarmholler.pending"]` holds job ids awaiting automatic delivery. Added on queue, removed on delivery or when the job turns `failed`/`expired`, and when the job is cleared. Several ready files are handed over one per second. No tracked-id workaround is needed: the server subscribes this client to deduplicated jobs. | `App.tsx`, `live-adapter.ts` |
| Clipboard | Secure context uses `navigator.clipboard.writeText`; plain HTTP falls back to a hidden textarea + `document.execCommand('copy')`. "Copied" is shown only when the copy returned true. | `ui/Results.tsx` |
| 4xx search errors | The adapter attaches the HTTP status to the error; the view shows the service's own message with the "could not run" title, and hides "Try again" for HTTP 400. Other failures keep the old offline/remote/search panels. | `live-adapter.ts`, `useLibrary.ts`, `ui/Results.tsx`, `library/copy.ts` |
| Source list retry | While the source list is empty after a failure it is retried at 1 s, 2 s, 4 s, 8 s, 15 s, 15 s…; a successful job poll that flips the connection mark online also retries at once. | `useLibrary.ts` |
| Clear | The Clear button asks first when any finished entry is `ready` with `delivery_count == 0` (inline confirmation panel, B9f). It sends the ids of finished jobs currently on screen: `DELETE /api/jobs?client=…&ids=…`. The toast reports the server's `cleared`, `files_removed` and `remaining`. | `ui/Downloads.tsx`, `App.tsx`, `live-adapter.ts` |
| Cancel | Active job cards show Cancel, which calls `DELETE /api/jobs/<id>?client=…`; errors are toasted. A job that ends as failed with `error == "Cancelled"` raises "Transfer cancelled" instead of "Transfer failed". | `ui/Downloads.tsx`, `App.tsx`, `useLibrary.ts`, `live-adapter.ts` |
| Paging focus | When the page number changes for the same search, `#lib-results` is focused (no scroll jump) and scrolled under the frozen bar. | `App.tsx` |
| Job list announcements | `aria-live` removed from `<ol id="lib-jobs">`; ready/failed/cancelled are announced through toasts. | `ui/Downloads.tsx` |
| Rendering | `setJobs` is skipped when every displayed field is unchanged (`sameJobs`); `RecordCard` is wrapped in `React.memo` and `onQueue` is stable; `GlassToaster` gets `gather={false}` on coarse pointers. | `useLibrary.ts`, `ui/Results.tsx`, `App.tsx` |

## 7. Automated checks

Run from the repository root unless noted:

```powershell
# UI source
cd live-ui; npm run typecheck; npm run build:live; cd ..

# deploy tool: gate, backup, atomic swap, log, pruning, rollback, failure paths (temp dirs only)
.\.venv\Scripts\python.exe -m unittest test_deploy_ui -v

# live adapter polling/merge/clear/cancel against a fake service (Node ≥ 22.18 runs the .ts source directly)
node --no-warnings --test test_live_adapter.mjs

# gate on the real build (read-only)
.\.venv\Scripts\python.exe tools\deploy_ui.py --check
```

`test_deploy_ui.py` never reads or writes the real root `index.html`; every test uses a temporary
directory. `test_live_adapter.mjs` stubs `fetch`; it opens no sockets. Neither test touches the running
service or the worker node.

## 8. Manual browser and device checks (not run by the build)

These need a real browser on a PC and a phone on the LAN address serving the deployed page.

**What was run during WP-10b/10c:** `npm run typecheck`, `npm run build:live`, `npm run build`,
`npm run build:proto`, `test_deploy_ui.py` (16 tests), `test_live_adapter.mjs` (7 tests), and a throwaway
headless-Chrome smoke (25 checks, all passing) that served `dist-live/index.html` from an in-memory mock
of the endpoints on `127.0.0.1`. The smoke covered: boot with `data-build="live"`; typed search; source
switch and Try chip auto-search (U-02); 400 message without Try again (U-09); 500 with Try again through
the press path (U-12); Next paging focus/scroll and `offset=40` (U-07); incremental `since=` polls and a
single `/api/info` read (U-05); two jobs merged and kept across incremental polls; Clear confirmation,
ids on the wire and server counts in the toast (U-11); Cancel (DELETE `/api/jobs/<id>?client=…`) and the
"Transfer cancelled" toast; a pending handoff surviving a page reload (U-06); no uncaught exceptions.

**Not run (still manual below):** anything against the real running service (nothing was deployed), the
clipboard success path (headless Chrome refused the copy, so the label correctly stayed empty — the
"Copied" outcome and the plain-HTTP textarea fallback were not observed), the 400/500 queries are mock
ones rather than the live server's real rejections, polling pause in a really hidden tab and backoff
timing in a real network outage, screen-reader behaviour, smoothness on a phone, and iOS Safari /
Android Chrome download policies for staggered automatic handoffs.

PC (Chrome/Edge, `http://127.0.0.1:8743/`):

1. Search `algebra`; wait for "Searched"; click another source tab → a new search starts (button goes
   Searching → Searched, results change). Repeat from the "No matches" state with a Try chip.
2. Force a failure (stop the service, search, restart, press "Try again") → search runs again through the
   button and the button's states play.
3. Enter a query the server refuses with 400 (e.g. an over-long or over-broad query such as `a* zzzz` if
   it hits the limit) → the panel shows the server's own message, no "Try again".
4. Page 2 with Next → page scrolls so results sit under the frozen bar and focus moves to the Results
   section (Tab from there enters the first record's controls).
5. Queue a small item; while it is active its card shows Cancel; press Cancel → job ends "Cancelled" and
   the "Transfer cancelled" toast appears. Cancel a queued item behind an active one as well.
6. Clear with a ready file never saved (`delivery_count == 0`) → confirmation panel appears, Esc/Keep
   dismisses it, Remove finished clears and the toast shows the server's counts. Clear when only failed or
   already-saved entries exist → no confirmation.
7. Let several jobs become ready together → at most one handoff per second; each file arrives once.
8. Reload while a job is still pending → the file is handed over automatically when it becomes ready;
   reload after delivery → no second download. Clear that ready entry → no stale pending id remains
   (`localStorage["swarmholler.pending"]`).
9. With a job active, hide the tab for a minute → no job requests in the network panel while hidden; on
   return one full request (no `since`) runs at once. Later polls show `since=<cursor>` and only changed
   jobs in the response. Stop the service while polling → intervals grow 0.7 s → 1.4 s → … → 15 s;
   restart → recovers.
10. Open the page while the service is stopped, then start it → source tabs appear without a manual
    reload.
11. Screen reader: job list changes do not announce every poll; ready/failed/cancelled toasts do.

Phone over `http://<LAN address>:8743/` (plain HTTP, not a secure context):

1. Search, switch source, Try chip (programmatic search) — same as PC step 1.
2. Copy checksum → button shows "Copied" and the checksum is on the clipboard; this exercises the
   textarea fallback. (In a desktop browser on `http://<LAN address>:8743/` the same fallback applies.)
3. Next on the footer pager → view scrolls up to the results; focus does not open the keyboard.
4. Two or more ready files in one poll: whether iOS Safari and Android Chrome allow the staggered
   automatic downloads; each handoff is one second apart.
5. Toasts arrive without the page gather animation (`gather={false}` on coarse pointers).
6. Scroll smoothness while a job is downloading; touch-target size of Cancel, Clear, pager.
7. Queue an item, let the phone discard the tab, reopen the page → Downloads still lists the job and the
   file is handed over when ready.

## 9. Server-side notes

- The page relies on `GET /api/jobs?client=…&limit=14[&since=<cursor>]` returning `{jobs, cursor}`,
  `DELETE /api/jobs?client=…&ids=a,b,c` returning `{cleared, remaining, files_removed}`, and
  `DELETE /api/jobs/<id>?client=…` for cancel. These are in `webapp.py` / `download_jobs.py`.
- `webapp.py` serves `ROOT / "index.html"` through `Application.page_asset()` (stat-keyed cache + ETag;
  optional gzip); there is no page-path parameter. `test_webapp.py` does not reference the deployed page,
  so tests do not depend on it. `tools/deploy_ui.py` always targets the root file unless `--target` is
  given for a temporary test directory.

## 10. Liquid Glass in page styles

The vendored kit stays identical to upstream, so both front ends follow these rules in their own code.

- **Paint see-through fills behind glass as a layer.** The kit takes the first ancestor with a `background-color` as the surface under the glass and ignores its alpha. A 4% blue row hover reads as solid blue, so the button turns dark and stays dark until something makes it redraw. On any box that holds a glass control, write `background: linear-gradient(var(--chip), var(--chip))`, not `background: var(--chip)`. The kit skips gradients when it picks the surface and still draws them behind the glass.
- **Give tinted glass a colour.** `material="tinted"` takes its colour from the button's own background. Without one, no glass is drawn and only the label shows. Use the default clear material, or add a `bg-…` class.
- **Do not wrap a glass button in a menu trigger.** `GlassDropdownMenuTrigger` draws its own glass and starts the menu. If it wraps a `GlassButton` with `asChild`, the menu opens but you cannot see it. Use `asChild` only for a `GlassButtonGroupItem` in a `GlassButtonGroup`.
- **Give the page container no focus outline.** A click focuses `main`, and the next key press then draws a box around the whole page.

`test_babel_frontend_controls.py` checks all of these.

## 11. Time display and file actions

Pages show time in a short flight style, so that it does not wrap.
The Babel functions are in `babel/frontend/src/library/time.ts`. Do not write a new date format.

| Value | Format | Example |
| --- | --- | --- |
| Date and time, this year | `DDMMM HH:MM`, 24-hour, local time | `23DEC 00:22` |
| Date and time, other year | `DDMMMYY`, no time | `23DEC25` |
| Date only | `DDMMMYY` | `23DEC26` |
| Month | `MMMYY` | `DEC26` |
| Age | `now`, `5m`, `3h`, `2d` | `3h ago` |

- In Babel, use `<Stamp at={…}>` for a time. The tooltip gives the full date.
- Each list of files uses one More actions menu, `useFileActions` in `ui/FileActions.tsx`. Add a new action there, not in one view.
- A right-click on an item opens the menu. The F2 key renames the file. The Delete key moves the item to the trash.
- The user can undo "Move to trash". "Delete permanently" is available only in the trash, and it asks first.
- A member cannot restore or delete an item that an administrator removed.
- "Delete permanently" never removes a file that belongs to the reading room.
