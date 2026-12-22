# "The live catalogue is busy": remote-member incident, 22 Dec 2026

Scope: Source Z live lane in the Library of Babel page (`:8750`) and the legacy service (`:8743`).
Times are UTC (same as London in December).

## 1. What the member saw

A remote member searched "FDE". Source Z returned 7 fresh results, but every card showed a disabled
Download button with "The live catalogue is busy. Try again in a moment." under it, plus the same text
as a lane banner with a **Try again** button.

## 2. What actually happened (logs)

| Time | Source | Event |
|---|---|---|
| 15:03:59 | Babel access log | `GET /api/live/search` (the "FDE" search) |
| 15:04:01.899 | Babel access log | `POST /api/jobs` (zlive) → 202 |
| 15:04:01.827 | `swarmholler-server.log` | job `0b7cc535` started, mode `zlive` |
| 15:04:02.082 | Babel access log | `GET /api/live/status`: the page's one status read after queueing, taken *during* the download, so `available:"busy"` |
| 15:04:09.466 | `swarmholler-server.log` | job ready: `FDE模式行业观察与实践 (腾讯研究院).pdf`, 44,085,605 bytes |
| 15:04:11, 15:04:42 | both logs | file delivered to the member twice (complete) |
| 15:04:19, 15:05:41 | Babel access log | two more live searches; **no status read**, so the page still showed "busy" |
| 15:11:33 | Babel access log | next `GET /api/live/status` (page reload) |

The download succeeded in 8 seconds. The service was idle from 15:04:09. The "busy" display was a stale
snapshot that nothing refreshed. No `409 busy` was ever returned (none in the logs). The only other live
errors in the Babel log are 3 × `503` on search (upstream `bad_output`) and 2 × `429` on queue (allowance).

## 3. Root causes

### UI (what the member hit)

1. `/api/live/status` is read on page load and right after a queue, and never again. New searches,
   Refresh and **Try again** did not re-read it, so **Try again could not clear the message**.
2. `gateReason()` treated any `available` other than `ready` as a reason to disable Download on every card,
   and printed that reason on every card (7 identical lines).
3. `statusMessage()` also turned `available:"busy"` into a lane-wide warning banner.

### Backend (would hit as soon as two members download)

4. `status()` reported `available:"busy"` to **all** members whenever **any** live download was running.
   A normal, seconds-long download looked like an outage to everyone.
5. `POST /api/jobs` refused a live download with `409 busy` while another was running, instead of queueing it.
6. Slot bugs in the job worker:
   - A second live job that reached a worker while the first held the slot failed with `busy`, and its
     generic exception handler called `release_download_slot()`, **freeing the first job's slot**, so a
     third download could then overlap it.
   - A live job cancelled right after taking the slot went through `except JobCancelled`, which did not
     release it. The slot then **stayed "busy" for everyone until the service restarted**.
7. Live jobs shared the two transfer workers, so a waiting live job would also have blocked torrent jobs.

## 4. Changes

### Backend: `zlib_live.py`, `download_jobs.py`, `webapp.py`

- **Owner-scoped slot.** `acquire_download_slot(owner, wait=, should_stop=)` and `release_download_slot(owner)`.
  Only the holder can release, so one job can never free another's slot. A slot held past
  `download_timeout + 300 s` is reclaimed and logged as live event `slot_reclaimed`, so "busy" can never
  stick.
- **Serial live lane.** `JobManager` runs `zlive` jobs on their own thread `swarmholler-live-0` with its own
  FIFO queue. Live downloads still run one at a time against the upstream. They queue instead of failing,
  and never occupy the two transfer workers. Restart requeueing routes by mode. Every exit path of a live
  job releases its slot in `finally`, including cancellation.
- **Admission.** The request-side check no longer refuses because a download is running. The member's
  queued live jobs (`JobManager.live_pending(client)`) count toward `client_cap`, so queueing cannot exceed
  the cap.
- **Status.** `available` is `ready` while downloading. New member fields: `download_active` (bool) and
  `download_waiting` (int). Neither carries any private data.
- Queued live jobs show "Waiting for the live source" in Downloads.

### Babel UI: `babel/frontend/src/**`

- A running download never disables Download, and the lane shows no "busy" banner.
- Status is re-read on every search, Refresh / Try again, tab focus (at most every 15 s), every 60 s while
  the lane is open and visible, and 8 s after a queue. A failed status read keeps the last good status
  instead of switching the lane off.
- Library-wide reasons (downloads off, sign-in needed, allowance used up) appear once in the lane.
  Cards print only their own reason (ZIP collections).
- The confirmation says "Another live download is running. Yours starts automatically right after it."
  (or how many are waiting).
- Compatibility with a host that still answers `409 busy`: the dialog shows "Waiting for the other live
  download to finish…" and retries every 3 s, up to 6 times. This is safe because `busy` is returned
  before anything is downloaded or any allowance is used.

The LAN page (`live-ui`) needs no rebuild: it gates on the same `available` field, which the backend no
longer sets to `busy`.

## 5. Verification

- `test_zlib_live` 33/33. The old test that required a `busy` refusal was replaced by tests for: no
  refusal while a download runs (status `ready` + `download_active`); two live jobs on two workers both
  finish; downloads never overlap; owner-scoped release; waiting succeeds when the slot frees; waiting
  stops on cancel; stale-slot reclaim; a cancelled running job frees the slot; queued jobs count toward
  the cap.
- `test_webapp` 30/30, `test_babel_live` 19/19, `test_ingestion_durability` 10/10, `test_hardening` 9/9,
  `test_retrieval` 7/7. The first `test_retrieval` run had 1 error in its real loopback BitTorrent test,
  which does not touch live code. The rerun passed.
- Babel frontend `npm run typecheck` passes.
- Browser check of a scratch live build behind a mock library API (outside the repo), replaying the
  incident with a download that stays active for 10 s:
  - New host: after Download on card 01, all cards stay enabled with no banner or card text. The
    confirmation for card 02 shows the queue note. No console errors.
  - Old host (`available:"busy"`, `409 busy`): cards stay enabled. Card 02's dialog waits, then queues
    on its own once the first download ends. Both jobs appear in Downloads and no error is shown.

## 6. Rollout (done 22 Dec 2026, owner-approved)

1. **Babel page** (no restart; members get it on reload). It is compatible with the current backend:
   ```powershell
   npm --prefix "E:\Documents E\swarmholler-AA\babel\frontend" run build:live
   ```
   Rollback: `git checkout -- babel/frontend/dist-live/index.html`. Served SHA-256 before this change:
   `f38214baa0633558bbaac76646c7379f53ca3e8751e6509e9ec9207c6d1996ec` (identical to git HEAD).
2. **Legacy service** (Python changes load only on restart). Follow `docs/OPERATIONS.md` → "Before
   restarting the service": wait until no `resolving` / `downloading` / `verifying` / `converting` rows,
   then `Stop-ScheduledTask` / `Start-ScheduledTask` for `Swarmholler Library (loopback 8743)`. Check:
   `GET /api/live/status` contains `download_active`.

Rollout record:

- **15:31 UTC, page built** (owner approved the build command). SHA-256 before
  `f38214baa0633558bbaac76646c7379f53ca3e8751e6509e9ec9207c6d1996ec`, after
  `6691719e553dc0e815ea4710db0b5814560d0230096a41ed78bd98eb849783ae`. The new queue wording is present
  and the old "busy" text is gone. `GET http://127.0.0.1:8750/` serves the new hash. A copy of the old
  page is in the session scratch folder, and git HEAD has it too.
- **15:32:33 UTC, service restarted** (owner: "Restart when idle"). The queue had 0 active rows right
  before the stop. Afterwards `/api/health` returned `ok`, and member `/api/live/status` returned
  `available:"ready"`, `download_active:false`, `download_waiting:0`. The new code is running.

## 7. Follow-ups (not done)

- **Parallel downloads across pool accounts.** Each pool account has its own `ZLIB_DATA_DIR`, so one
  download per account could run at the same time. It needs per-account locking in `_download_with_pool`
  and a check that concurrent downloads on different accounts do not disturb quota accounting.
  Downloads take 1–11 s today, so the serial lane already keeps waits short.
- **Pool-quota pre-count.** Like the per-member cap, the shared pool count does not yet include queued
  jobs. With 7 left and 8 queued, the 8th fails with `quota_exhausted` when it starts.
- **ZIP collections** are still not downloadable (known gap, `zlib_live.py` extension allowlist).
- **Search `bad_output`** (3 × `503`): worth capturing the raw shape next time it happens.
