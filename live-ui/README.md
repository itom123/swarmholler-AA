# Live UI build (private)

This folder is the private, wired build of the Liquid Glass page from `design-pack/source/`.
The design pack itself was not edited. Full build, deploy and rollback procedure: [`../docs/UI.md`](../docs/UI.md).

The glass kit in `src/components/liquid-glass/` is [bilalgursen/liquid-glass](https://github.com/bilalgursen/liquid-glass) v3.4.26 (MIT, commit `eb79ea775ff7f099145a2731c4468dc756337fbf`), vendored unmodified with its licence at `src/components/liquid-glass.LICENSE`. Attribution and update policy: [`../THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md), [`../docs/UPSTREAMS.md`](../docs/UPSTREAMS.md).

## What was wired

`src/library/live-adapter.ts` connects the screen to the existing service:

| Adapter call | Service calls |
|---|---|
| `sources()` | `GET /catalogs`, `GET /api/info` (read once at load; 8 s timeout) |
| `search()` | `GET /search?catalog=…&offset=…&q=…&title=…&author=…` for local sources; `POST /archive` for `D6 · Remote` |
| `queue()` | `POST /api/jobs` with the existing file / open-access / alternate payloads |
| `jobs({ full })` | `GET /api/jobs?client=…&limit=14`, plus `&since=<cursor>` for incremental polls; changed jobs are merged by id, a full listing (no `since`) replaces the merge |
| `clearJobs(ids)` | `DELETE /api/jobs?client=…&ids=a,b,c` — removes only those finished jobs; the reply's `cleared`, `remaining` and `files_removed` are shown |
| `cancelJob(id)` | `DELETE /api/jobs/<id>?client=…` — stops one queued or active transfer |

Public labels stay anonymous: `All local`, `D1`–`D5`, `D6 · Remote`, optional `D7`.

The adapter is not the only hand-written file: nine source files differ from the design pack
(`App.tsx`, `main.tsx`, `library/{copy,live-adapter,types,useLibrary}.ts`, `ui/{Downloads,Results,SearchArea}.tsx`, plus `app.css`).

## Live additions

- **Build marker.** `index.html` carries `data-build="%MODE%"`; the live build is `data-build="live"`, the prototype build is `data-build="production"`. The deploy gate checks it.
- **Programmatic search.** Every search started by a source switch, a Try chip or the failure panel's "Try again" goes through the Search button's press path (`press` + `key={press}` on the GlassActionButton, with a short retry if the button is not yet mounted). A failed page turn keeps the current page and raises a toast.
- **Job polling.** One request in flight at a time with a "run again" bit; 8 s `AbortSignal.timeout` on every job fetch; failures back off 0.7 s → 15 s; the timer pauses while the tab is hidden and polls once (full) on return; incremental `since=<cursor>` answers are merged by id; the job list is only replaced when a field changed.
- **Handoff across reloads.** Pending automatic handoffs live in `localStorage` under `swarmholler.pending`; terminal jobs are pruned; several ready files are handed over one per second. Jobs deduplicated to another browser's entry need no tracked-id list: `JobManager.submit` subscribes this client to the existing job, so the plain job list includes it.
- **Clipboard.** "Copied" appears only after the copy succeeded; plain-HTTP pages use the hidden-textarea `execCommand('copy')` fallback.
- **4xx search errors.** The service's own message is shown; "Try again" is hidden for HTTP 400.
- **Source list retry.** If `/catalogs` fails at load the tabs are retried with backoff (1 s → 15 s) while the list is empty, and immediately when the connection mark returns.
- **Clear with confirmation.** When a finished entry holds a ready file with `delivery_count == 0`, Clear first asks. Only the finished ids on screen are sent, and the toast shows the service's `cleared`, `files_removed` and `remaining` counts.
- **Cancel.** Active job cards carry a Cancel button.
- **Paging and accessibility.** Changing page scrolls to and focuses `#lib-results`; the job list is no longer an `aria-live` region.
- **Rendering.** `RecordCard` is memoised, `setJobs` is skipped for unchanged polls, and `GlassToaster` uses `gather={false}` on coarse pointers.
- **Clear all** in the Downloads header reads `Clear finished` while an active transfer is running. `download_jobs.JobManager.clear_jobs()` handles file sharing and in-use checks.
- **Stronger alternate-action contrast**: secondary and ghost action buttons use explicit tinted fills, dark/high-contrast text and inset rings in both light and dark themes.
- **Honest download ETA**: the Downloads detail shows `ETA estimating…` until the backend has a speed sample, then formats minutes/hours (`ETA 2m 05s`, `ETA 1h 10m`) instead of falling back to `1s`.
- **Torrent expectation notice**: while a `File` (BitTorrent) job is active, Downloads shows a `keep--swarm` info line explaining that speed depends on seeders, ETA is only an estimate, and larger files get more time automatically. Active torrent cards add the stage line `Shared torrent · speed varies with seeders online`.

## Build and deploy

From this folder (`npm ci`, not `npm install`, for a reproducible install; Node ≥ 22.12):

```powershell
npm ci
npm run build:live        # runs typecheck first, then vite build --mode live -> dist-live\index.html
```

- `npm run build` is an alias for the live build (no typecheck step).
- `npm run build:proto` builds the design prototype (simulated service, sample data) into `dist-proto\`. It carries `data-build="production"` and "Prototype controls", and the deploy gate refuses it.
- No build writes outside `live-ui\`. `..\index.html`, the page the service serves, is replaced only by `tools/deploy_ui.py`.

Deploying is the owner's decision; agents stop at a merged pull request (see the [root README](../README.md)). Deploy and roll back from the repository root **only** through the script (gate, backup, atomic `os.replace`, log):

```powershell
python tools\deploy_ui.py --check     # gate only
python tools\deploy_ui.py             # deploy dist-live\index.html over index.html
python tools\deploy_ui.py --rollback  # restore the newest saved release
```

Never roll back with `git checkout`, `git stash` or `git restore`: HEAD holds an obsolete page. Never copy `dist-live\index.html` over `..\index.html` by hand — an in-place copy can be read half-written. The server reads `index.html` on each `GET /`, so no restart is needed after a page-only rebuild. `webapp.py` adds `font-src 'self' data:` and `img-src 'self' data: blob:` to the page CSP so the self-contained fonts and Liquid Glass canvases work. Restart the service if `webapp.py` changes.

## Files

- `src/` — the page source; see the list of files that differ from the design pack above. Liquid Glass kit (`src/components/liquid-glass/`) untouched.
- `dist-live/index.html` — the latest live build (deployed only by `tools/deploy_ui.py`).
- `dist-proto/index.html` — the design prototype build; never deployed.
- `releases/index.<UTC time>.html` — backups written by the deploy script, git-ignored, newest 10 kept.
- `legacy-index.html` — saved copy of the previous pre-Liquid-Glass page; manual last resort for rollback only.
