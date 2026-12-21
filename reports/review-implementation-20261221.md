# Review implementation — first tranche (2026-12-21)

Source: `topology-handover-20261221/claude-review-output/03-upgrade-plan-for-implementing-agent.md`.

No service restart, remote deployment, git commit, or push was performed. The running service keeps its old loaded Python while files on disk are updated; the root page still has its pre-change hash and was not replaced. `live-ui/dist-live/index.html` was rebuilt from the changed source.

## Landed

| Work package / finding | Change |
|---|---|
| WP-1 / F-02 | New `instance_lock.py`; `JobManager` takes a non-blocking per-queue OS lock before reconciliation and keeps it until clean shutdown. `build_server()` binds before constructing `Application`; the CLI reports an already-running queue with exit code 2. |
| WP-2a/b / F-03 | Open-file jobs receive the configured `--timeout`; alternate archives use the size-scaled peer budget capped at 6 h and `SWARMHOLLER_MAX_TRANSFER_SECONDS`. Expected archive/file size is sent to the worker. |
| WP-2c/d/e / F-04, F-08 | Cancel support for queued and active jobs through `DELETE /api/jobs/<id>`; progress callbacks raise `JobCancelled`, causing existing child cleanup paths to terminate work. Worker supports `stall_seconds` and emits `stalled`; peer progress uses allocated blocks where available rather than sparse apparent size. |
| WP-3a/b/c / F-05 | Typed `TunnelUnavailable`, `WorkerError`, and `TransferStalled`; JobManager stores honest SSH/worker/stall errors, strips local delivery-root paths, and logs through a rotating `logs/swarmholler-server.log` when launched with `--serve`/`--open`. Stage timing columns (`resolve_seconds`, `transfer_seconds`, `postprocess_seconds`, `fail_stage`) are stored. Warnings from unexpected job failures include tracebacks. |
| WP-3d | `GET /api/health` reports tunnel mode, last success time, and last error. |
| WP-4a/b/c/e/f/g/h/i/j / F-06, F-09 | `GET /api/jobs` requires a nonblank client token; obsolete `/save` route removed; default client allowlist is loopback plus local `/24`s and `--allow-net CIDR` overrides it; socket timeout 30 s; all-catalog offset clamped to 2,000; admission limits 10 active jobs/client and 100 total; remote lookup rate-limited and raises `ScryError` rather than `SystemExit`; `/api/info` no longer returns hostname, SSH alias, or LAN URLs; only a response reaching the final byte increments `delivery_count`/extends retention. |
| WP-4d | `/status` is single-flight cached for 10 minutes and reports cache age. First call can still populate the cache synchronously. |
| WP-5a/b/c/d/e | Never-started queued jobs are requeued on startup while only started nonterminal jobs fail. `job_clients` subscriptions make deduped jobs visible to every subscriber and keep files until the last subscriber clears. Open-file staging uses the `.swarmholler-` prefix. Shared `fsutil.publish()` tries hard link, then atomic rename, and never byte-copies. Cleanup retries transient sharing violations for up to 30 s before failing an alternate job. Converter temp dirs tolerate cleanup errors. |
| WP-11a | Native shards are queried and interleaved round-robin with quota growth; pagination is stable and all shards contribute to page 1. `_query` shares a 2 s deadline. Short prefix tokens (<3 chars) lose `*`; prefix budget is 4; CJK tokens retain prefix matching; colon-shaped misses fall back to text search. Other catalog adapters set a 2 s SQLite progress deadline. |
| WP-11d (partial) | `native_aa.py import` builds atomic separate shards and is idempotent when the destination exists; module docstring corrected. |
| WP-10a follow-up / U-02 | Programmatic searches now force a fresh action button instance via a `press` key, so Try/source-switch searches are not dropped after a Searched state. `npm run typecheck` and `npm run build` pass; built page is in `live-ui/dist-live/index.html`, not deployed. |
| Hygiene | `.gitignore` now covers logs, local deployment notes, queues' lock files, UI generated outputs, test downloads, and the unrelated browser checkout. README/GUIDE updated for time budgets, queue/cancel/restart semantics, retention accounting, logging, health, and LAN allowlist. |

## Not yet done

- **WP-0**: no git branch, tag, or commit; repository visibility and machine-specific README values need an owner decision before committing.
- **Deployment**: restarting the service is required to load Python changes; remote worker changes (`hello`, URL/IP guard, size/disk checks, stall timer, upload cap, protocol version) are local in `sg_worker.py` only and have not been deployed. Batch all worker edits for one reviewed deployment.
- **WP-6 remainder**: worker slot files, nice/ionice, dedicated non-root forced-command SSH account, and worker hash/deploy script are not implemented/deployed.
- **WP-5 orphan sweep**: existing unreferenced files in `downloads\` are not auto-deleted; only newly prefixed open staging is swept.
- **WP-7**: job-store connection reuse, compressed/cacheable page, batched enrichment, incremental job polling are not implemented.
- **WP-10b/c remainder**: no UI deploy/rollback tool, Cancel button, clipboard fallback, polling in-flight/timeout guard, persistence of handoff ids, 4xx messaging, hidden-tab pause, or results scroll/focus changes. The rebuilt UI has not been browser-tested or deployed.
- **WP-11b/c/d remainder**: fsync-before-publish, verification-failure cache eviction, shard `.ok` markers, one manifest-tool lock/journal mode, helper-tool fixes, zero-byte catalog handling, and cache-first manifest lookup are not implemented. The manifest mirror was already running; do not start a second writer or restart it without owner approval.
- **WP-12**: uncached manifest lookup still uses workstation metadata egress.

## Verification

- Full Python suite run one file at a time with tunnel disabled: 20 files, 100 tests, 99 passed, 1 skipped (optional bundle parser), 0 failed.
- New `test_hardening.py`: typed tunnel errors, worker HTTP URL/resolution gate, request bounds, publish fallback, retry cleanup, honest job error stage.
- Expanded `test_webapp.py`: single-instance protection, required client token, `/save` removal, cancel, open timeout, status cache, client allowlist, shared subscriptions, queued requeue.
- Expanded `test_native_aa.py`: three-shard interleaving, stable paging, colon fallback, short-prefix guard.
- Expanded `test_scimag_fetch.py` and `test_retrieval.py`: scaled/capped peer budget and expected size.
- Live job store checked read-only: mtime unchanged, 0 nonterminal jobs.
- Root deployed page SHA-256 unchanged; rebuilt `live-ui/dist-live/index.html` differs only because of source changes and remains undeployed.
