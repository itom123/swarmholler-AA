# Review implementation — complete plan record (2026-12-21)

Source work order: `topology-handover-20261221/claude-review-output/03-upgrade-plan-for-implementing-agent.md`.

All implementation work packages were applied to the local branch `review-implementation-20261221`. No push, live-service restart, remote worker deployment, or UI deployment was performed. Those are explicit deployment gates in the reviewed plan.

## Landed work packages

### WP-0 — Version-control baseline
- Local branch `review-implementation-20261221`; implementation commit and tag `reviewed-20261221`.
- Runtime, worker, queue, UI source, tools, ops wrappers, sanitised topology pack, tests and docs are now tracked.
- Machine-specific LAN address, local path, worker public address and deployment notes were moved out of tracked README text; real values live only in ignored `docs/local/deployment-notes.md`.
- `.gitignore` excludes generated/raw/private outputs, including `claude-review-output`, raw qbt results/report, `docs/local`, UI build outputs, logs, downloads test data, unrelated browser checkout and raw engine results.
- Added `.gitattributes`, `requirements.txt`, `docs/TOOLCHAIN.md`, README prerequisites/glossary/links and corrected launch/autostart/clone statements.
- Not pushed. The deployment tag `deployed-20261221` is intentionally not created because the running service and remote worker have not yet been restarted/deployed with this code.

### WP-1 — Single-instance safety
- `instance_lock.py`: OS-level non-blocking exclusive lock per queue database; PID diagnostic; lock retained until clean shutdown; worker-active shutdown keeps it until process exit.
- `JobManager` acquires the lock before `_init_db` reconciliation.
- `webapp.build_server()` binds the socket before constructing `Application`; failed bind cannot reconcile or delete live jobs.
- CLI exits 2 with the running PID when another manager owns the queue.

### WP-2 — Time budgets, progress, stall and cancel
- Open-file jobs receive configured `--timeout`.
- Alternate archives use `retrieval.torrent_timeout(size, timeout)`; cap is 6 h, overrideable by `SWARMHOLLER_MAX_TRANSFER_SECONDS`; expected size is passed to worker admission and final size check.
- Worker measures peer progress as `min(st_size, st_blocks*512)` on POSIX and supports `stall_seconds`, emitting `stalled` and exit 125.
- `DELETE /api/jobs/<id>?client=...` cancels queued or active jobs; progress callbacks raise `JobCancelled`, hitting existing child-termination/cleanup paths.
- JobManager has 10-active/client and 100-total admission limits; 429 on overflow.
- Timeout/progress/cancel/budget tests added.

### WP-3 — Logs, honest errors, timings, health
- Typed `TunnelUnavailable`, `WorkerError`, `TransferStalled`; JobManager stores SSH/worker/stall causes instead of peer-starvation text, strips local root paths, keeps stage and elapsed fields.
- Rotating `logs/swarmholler-server.log` (2 MiB × 5) plus stderr when serving; INFO logs for startup, job start/status/ready/fail, queue, cancel, clear, remote lookup, file delivery; no search-text INFO logging.
- `resolve_seconds`, `transfer_seconds`, `postprocess_seconds`, `fail_stage` persisted and returned.
- `GET /api/health` returns tunnel mode, last success, last error.
- Worker protocol v1 sends `hello` with version/hash/free; local client logs it and warns on hash mismatch.

### WP-4 — LAN boundary and cheap-request controls
- `GET /api/jobs` and clear require nonblank client token; old `/save` route removed; list uses subscriptions.
- Client address allowlist defaults to loopback + local `/24`s; `--allow-net CIDR` repeatable override; 403 outside; `docs/SECURITY.md` states reach and capability-link limits.
- `/status` single-flight cached for 10 minutes with stale-while-refresh and age; CLI warms it in background.
- All-catalog offset capped at 2,000; single catalog remains 100,000.
- Handler socket timeout 30 s.
- Remote lookup rate-limited per IP (2 s spacing, 60/hour), typed `ScryError`, malformed upstream replies map to 502 JSON rather than dropped connections.
- `/api/info` omits hostname, SSH alias and LAN URLs.
- Delivery count/retention extension only when the response reaches the file's final byte; partial/probe range does not count.
- Root page cached by `(mtime_ns,size)` and served gzip with ETag/304 and `Cache-Control: no-cache`.

### WP-5 — Queue durability, shared jobs, orphans and Windows-safe publish/cleanup
- Startup fails only started nonterminal jobs; unstarted queued rows are requeued oldest first.
- `job_clients` subscriptions: dedupe subscribes the second client; listing joins subscriptions; clear removes only that client's rows, deletes job/file only when no subscriber remains; any subscriber may cancel.
- Open-file staging uses `.swarmholler-open-` prefix; startup sweep covers it.
- Orphan sweep (startup + hourly when retention > 0) deletes only old direct files matching the two generated filename shapes and referenced by no active/ready row; never arbitrary user files.
- `fsutil.publish`: hard link, else atomic rename; no byte-copy fallback; used by retrieval, alternate extraction, open files and conversion.
- `fsutil.remove_with_retry` gives transient Windows locks up to 30 s; converter temp dirs tolerate cleanup errors.
- Optional clear-by-ids on `DELETE /api/jobs` supports UI “send ids on screen”.

### WP-6 — Worker hardening (local code; not deployed)
- Request `v=1`; first `hello` event with version/self SHA/free; compatibility with old local/remote peers.
- HTTPS host must be dotted DNS, resolves only to global addresses; curl pinned with `--resolve`, `--noproxy '*'`, no internal redirect following.
- Peer `expected_size` free-space admission `size + 512 MiB`; mid-transfer floor 256 MiB; HTTP response-size abort; final expected-size check.
- At most two workers via non-blocking `flock` slot files; `busy` event when both held.
- Peer upload default cap 1 MiB/s (env override), optional download cap; `nice -n 10` and `ionice -c3` when installed.
- Work-dir mtime touched every minute; local stderr read bounded to 64 KiB chunks.
- SSH alias validated; optional forced-command account supported by `SWARMHOLLER_WORKER_FORCED=1` (local client then sends only alias, no `runuser`).

### WP-7 — Performance
- `native_aa.search_digests()` batches exact digest lookups per shard chunk; `federation.enrich()` prefetches the page's digest set once and caches per digest.
- Measured read-only all-catalog `algebra` page after change: first run ~0.23 s (0.17 s inventory parse), warm ~0.06 s, under the 150 ms warm target.
- Job store uses one cached SQLite connection per thread; connections closed at shutdown with `check_same_thread=False` to allow safe cross-thread close.
- Incremental jobs API: `since` filter + `cursor`; UI merges by id, full-resyncs every 10 polls/on tab return/after clear/on limit hit.
- Page gzip/ETag/304 implemented as above.

### WP-8 — Worker deployment tool
- `tools/deploy_worker.py`: read-only `--check`, `--deploy` refuses dirty `sg_worker.py`, preserves `.prev`, installs root-owned mode 0755, rechecks hash, appends `docs/worker-deployments.md`; `--rollback` restores and verifies.
- Local worker hash checked against remote: local `f2e0964f…`, remote still `a7074ab3…`; mismatch is expected because deployment is owner-gated.

### WP-9 — Operations and documentation
- `ops/windows/run-server.cmd` below-normal-priority wrapper; `install-task.ps1` registers task with boot trigger, S4U principal, restart policy, bind/allow-net parameters; task XML template with placeholders.
- `docs/OPERATIONS.md` restart pre-check, start/stop, task install, logs/health, worker deploy/rollback, mirror caution, UI deploy, troubleshooting.
- `docs/WORKER.md`, `SECURITY.md`, `ARCHITECTURE.md`, `TOOLCHAIN.md`, `UI.md` added. README updated/sanitised with prerequisites, operator links, glossary, launcher/task distinction.

### WP-10 — UI/deploy
- WP-10a already fixed by reviewer; strengthened `build:live` to run typecheck first, engines >=22.12.
- `data-build="%MODE%"` marker; `tools/deploy_ui.py` gate, fsync backup into ignored `live-ui/releases/`, NEW + retrying `os.replace`, post-hash check, logs, rollback, check-only; `test_deploy_ui.py` 16 tests.
- All 11 WP-10c behavior fixes: robust programmatic searches/retry, polling single-flight/backoff/hidden pause/8 s timeouts/incremental merge, persisted pending handoffs, HTTP clipboard fallback, 4xx messaging/no retry on 400, source-list retry, Clear confirmation + ids + server counts, page focus/scroll, job-list aria-live removed, Cancel button, sameJobs skip/memo/coarse-pointer toaster.
- No root `index.html` write; dist-live remains built but undeployed. Manual device checks documented, not all observable in headless tests.

### WP-11 — Ingestion and maintenance
- WP-11a: fair native shard interleave, quotas/doubling, stable paging, 2 s SQLite deadlines across adapters, short-prefix drop/4-prefix budget, CJK prefix handling, colon fallback, bounded page work.
- WP-11b: fsync before all publishing links/replaces; verification-failure cached manifest eviction/refetch once; shard `.ok` markers/rename `.bad`; gzip errors caught; pending import exceptions reported.
- WP-11c: archive_map WAL; `add()` parses before write transaction/insert-or-ignore; shared manifest lock across mirror/gather/recover/prefetch/import_bundle/archive_map import; sqlite errors handled; Retry-After clamp; backoff/retry/prefetch/recover fixes; bundle cache mismatch repair.
- WP-11d: native import builds separate shard + idempotent; strict databases glob; zero-byte catalogs ignored; cache-first manifest lookup; prefixed temp dirs/stale cleanup; inventory memo/progress corrected; no live destructive actions.
- WP-11e: Windows locks covered by shared helper/tests; os.replace+retry where needed; CRLF curl -q; resumable/speed-limited builder fetches; symlink test skip; CJK already handled.
- Existing `manifests/tmp*` directories and zero-byte root `scimag.db` left untouched by design; no real maintenance writer was run.

### WP-12 — Manifest cache misses through worker
- New `net.py` shared HTTPS-through-worker redirect fetch; `releases.cached_manifest`, `scimag_fetch._manifest`, manifest retrieval use worker when tunnel enabled; local curl remains only when tunnel disabled/bulk tools.
- Tests assert cache-miss path calls `sg_tunnel.fetch_http` and never local curl.

## Verification evidence

- Python full suite, sequential, tunnel disabled: **27 files, 160 tests run, 159 passed, 1 skipped** (optional libtorrent binding in `test_import_bundle.py`), **0 failed**.
- UI: `npm run typecheck` pass; `npm run build:live` pass; deploy gate pass for dist-live; prototype gate refuses; `test_deploy_ui.py`: **16 passed**; `test_live_adapter.mjs`: **7 passed**; headless mock smoke run by UI subagent: **25 passed / 0 failed**. Root page hash unchanged `6a7c7a71…b6df84`; dist-live hash `3e8f22c3…39ebad`.
- Worker deploy tool tests: local hash/LF normalisation, alias validation, log append, dirty-tree gate pass; read-only remote check executed and correctly reported mismatch.
- Live job DB checked read-only before/after: no nonterminal rows; mtime untouched by implementation tests. No mirror/remote writes by implementation agents.

## Owner-gated not performed

1. **Restart live service** — needed to load Python changes. Service is still running the previous loaded code; check queue has no active jobs, then restart scheduled task per `docs/OPERATIONS.md`.
2. **Deploy UI** — run `python tools\deploy_ui.py` after reviewing root backup/rollback; then complete manual PC/phone browser checks in `docs/UI.md` (clipboard, touch, multi-file handoff, screen reader).
3. **Deploy worker** — local `sg_worker.py` differs from remote; use `tools\deploy_worker.py --deploy --host sg-01` after review/approval. All worker edits should go in one deployment.
4. **Dedicated non-root forced-command SSH account** — code supports `SWARMHOLLER_WORKER_FORCED=1`; creating the key/authorized_keys account and editing owner's SSH config remains owner-coordinated.
5. **Restart mirror** — running mirror still uses its previously loaded code; edits apply next start. Do not start another writer or restart without checking its state.
6. **Push** — local commits/tags only; no push to GitHub.
7. **Existing orphan files and old `manifests/tmp*`** — not manually deleted; new sweeps handle eligible files on next service start; zero-byte `scimag.db` remains untouched.
