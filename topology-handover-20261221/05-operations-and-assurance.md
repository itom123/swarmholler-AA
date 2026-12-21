# 05 — Operations, Controls, and Assurance

## 1. Runtime model at snapshot

| Process/thread | Count | Blocking behaviour | Cleanup / supervision |
|---|---:|---|---|
| HTTP request handlers | Thread per connection/request | Search calls, file streaming, JSON writes | Daemon threads owned by server |
| Search adapter pool | Up to 4 per D0 query | Waits for adapter results | Thread pool context per call |
| Job worker threads | Default 2 | One job end-to-end; can block on resolver, tunnel, converter | Daemon threads; queue `task_done` in `finally` |
| Cleaner | 1 when retention > 0 | Sleeps cleanup interval, sweeps expiry/staging | Daemon thread stopped by event on shutdown |
| Tunnel stdout receiver | 1 per active tunnelled job | Blocks on pipe read, writes local staging | Daemon thread joined/cancelled by caller |
| SSH watchdog timer | 1 per active tunnelled invocation | Fires at configured timeout + 10 s | Cancelled in caller `finally` |
| Remote worker | 1 per active worker invocation | Reads request, runs one engine, emits events, streams output | Removed in outer `finally`; stale sweep on next start |
| Remote transfer/HTTPS engine | 1 per active job | Network I/O | Explicit terminate → wait → kill path |
| Maintenance mirror | 0 or 1 persistent coordinator plus 2 fetch workers | Multi-hour mirror pass | Lock file, persistent backoff, operator-controlled |

The HTTP server sets `daemon_threads`-style shutdown through its application close path, but process exit does not imply in-flight jobs succeeded: they are reconciled as failed on next start. A graceful shutdown stops the job workers and cleaner; abrupt termination leaves filesystem and SQLite recovery to startup sweeps and WAL.

## 2. Configuration surface

Values are shown as logical knobs because real paths, hosts and environment names are redacted.

| Knob | Default / bound | Effect | Review concern |
|---|---|---|---|
| Listen address | Wildcard by default; loopback selectable | LAN vs local-only reachability | Default exposes API to LAN; no auth |
| Listen port | Configured constant | Binds HTTP | Port conflict handling; Windows exclusive bind |
| Delivery root | Program-relative directory, overrideable | Final, staging and converted files | Must be on a hard-link-capable filesystem for atomic publication; containment checks use this root |
| Queue state store | Program-relative SQLite file, overrideable | Durable job rows | Multiple processes could share it without shared in-memory queue |
| Base transfer timeout | 600 s default, positive integer | HTTPS/conversion timeout; lower bound for peer transfers | Per-operation totals may compound across resolve + transfer + convert |
| Peer timeout budget | `max(base, 300 s + 60 s × ceil(size/MiB))` | Allows slow peer jobs | Based on expected size, checked only after member selection |
| Retention | 24 h default; `0` disables expiry | Time from ready/last full delivery to sweep | Staging cleanup is independent and mandatory |
| Cleanup interval | 60 s default | Sweeper cadence | Expiry is eventual, not exact |
| Job workers | 2 by default; clamped to at least 1 | Concurrent job executions | No upper bound from config validation beyond operator choice |
| Egress mode | Remote alias by default; local/direct modes recognized | Selects SSH worker vs local subprocess | `--tunnel-host local` or env override bypasses egress isolation |
| Worker SSH executable | PATH discovery or explicit override | Launches tunnel | Operator override can alter trust path |
| Remote worker path/account | Fixed constants | Fixed remote command | Tight coupling to deployment layout |
| Converter executable | Explicit override, PATH, then platform-specific common locations | Legacy compatibility conversion | Optional dependency absent → job fails only when conversion needed |
| Worker work root | Environment override or system temporary directory | Private staging and 24 h stale sweep | Shared temp filesystem can be noisy; sweep only owned prefix dirs |
| Worker free-space reserve | 512 MiB | Reject job start | Multiple workers can each pass and collectively exhaust |
| Mirror free-space reserve | 24 GiB | Pause mirror pass | External writers can consume reserve after check |
| Mirror workers / interval | 2 / 4 s between uncached starts | Politeness and throughput | Fixed, not adaptive to latency |
| Remote gateway credential | Environment variable or user-home key file | Bearer token for metadata queries | File permissions, environment leakage, rotation/revocation not modeled |
| Body limit | 16,384 bytes | Caps metadata/control POSTs | File uploads not accepted over this API |
| Manifest cap in worker | 64 MiB | Caps stdin blob | Large manifests still permit large memory/disk pressure per concurrent job |

## 3. Controls observed in the design

### 3.1 Boundary and request controls

- Host header must be a syntactically valid authority; wildcard, userinfo, path, query and fragment are rejected.
- Allowed host is localhost, configured machine names, or an IP literal classified loopback/private/link-local/non-global.
- Mutations check Fetch Metadata when present and require Origin equality when Origin is present.
- JSON request bodies are size-capped; Content-Type must be JSON for JSON endpoints; non-object JSON is rejected.
- Job identifiers are 128-bit random hex values; paths to job IDs are regex-constrained.
- Page XSS surface is reduced by rendering records as escaped React text plus a narrow formatter that removes a few known formatting tags, and by a self-only CSP. Inline code is allowed for the bundled UI, so CSP is not a substitute for correct escaping.
- Response headers disable MIME sniffing, framing, referrer leakage, and caching of private/job content.

**Limits:** these controls mitigate browser cross-site requests and DNS rebinding to a local service. They do not authenticate users, encrypt LAN traffic, or protect against a hostile LAN peer. Job listing is unfiltered when the optional client value is omitted or blank, and read-by-ID/file routes do not check the client token; a reachable non-browser client can therefore enumerate recent jobs and fetch any ready file link it receives.

### 3.2 Filesystem and publication controls

- Final mapped-file destinations are derived from a validated 32-hex content digest plus an allowlisted extension; unknown extension becomes `bin`.
- Delivery paths are resolved and checked to remain under the delivery root; symlinks, directories and missing files are rejected at validation and serve time.
- Archive member names never become paths. The extraction stream writes to a fixed name inside a private temp directory.
- Temp files are mode-restricted on POSIX before publication; final payload files are hard-linked from private staging, so the final name cannot expose a partially written file in the normal hard-link path.
- File existence short-circuits produce a fresh job only when no active/ready row exists; existing final destinations are never overwritten by the normal path because overwrite is disabled and hard-link creation fails on collision.
- Job cleanup validates referenced paths before deletion and checks references from other job rows.
- Converter runs with a private empty configuration directory per invocation and a private temporary candidate path.

**Limits:** fallback copy after hard-link failure is not atomic; metadata/path checks and later opens are separate operations unless the underlying handle is opened safely; same-user maintenance scripts can modify or delete files outside the API's checks.

### 3.3 Remote worker isolation controls

- Unprivileged worker account; fixed argv; SSH strict host-key checking; batch mode; connect timeout.
- No listening control port, no persistent profile, no credentials stored on worker.
- Private per-job directory; child stdout/stderr redirected to private log; stdin null for child; selected transfer output fixed to `payload`.
- Worker emits completion before stdout bytes; local side verifies returned length equals declared completion size.
- Signal handlers for TERM/HUP/INT; timeout watcher; explicit terminate/wait/kill; outer `finally` removes directory.
- Peer engine runs with overwrite and auto-renaming disabled, seeding disabled, LPD and follow-* disabled, limited listen range, bounded peers/open files and request threshold. DHT is enabled in production mode.
- HTTPS engine runs curl quiet/fail, HTTPS protocol only, maximum time and file size, explicit output, status/redirect write-out.

**Limits:** URL validation is syntactic and does not block private DNS answers; no OS-level sandbox/cgroup/namespace isolation is described; remote worker runs with the account's full outbound access; no per-job aggregate bandwidth cap is described; child process termination does not explicitly address grandchildren beyond the directly spawned engine.

### 3.4 Integrity controls

- Pinned bootstrap inputs are SHA-256 checked before use.
- Manifest fingerprint check precedes indexing/selection.
- Member selection returns only one index/size or fails.
- Transfer result is checked against expected size and 128-bit digest on the workstation before publish.
- Alternate containing archive is intermediate and deleted before ready.
- Direct HTTPS artifacts receive size cap, structural container checks, and optional external validator; no content digest is available unless metadata supplies one.
- Ephemeral FTS terms are checked for integrity before shard stores are published.
- Converted outputs are opened as ZIP-like packages, tested for corrupt members, required marker/package files checked, and non-trivial document content required before publish.
- SQLite read queries often use immutable/read-only URI; the job store sets WAL, busy timeout and synchronous NORMAL.
- Mirror manifest rows are inserted per release inside a transaction; a failed parse normally prevents row insertion.

**Limits:** direct HTTPS objects have weaker identity guarantees than content-digest jobs; a structurally valid file can still be malicious or wrong. Digest equality is consistency with a catalog record, not proof of safety or correctness. Converter validation is not a full content sanitizer.

### 3.5 Credential and query-generation controls

- Remote metadata credential is read from an environment variable or user-home file and sent only to a fixed HTTPS gateway as a bearer token.
- Inputs placed into generated upstream SQL are constrained: family and type allowlists/regex; identifiers normalised; ordinary terms reduced to Unicode alphanumerics; CJK terms require length two and are escaped into SQL string contexts after rejection of quote characters; tokens passed through a query helper; row limit clamped to 100.
- Candidate identifiers from remote rows are retained in separate candidate fields unless a trusted key maps to a content digest. Multiple ambiguous identifiers do not become a primary identifier.

**Limits:** generated-query safety deserves branch-by-branch review because this is string-built SQL; error responses could echo upstream detail; bearer tokens can leak through process environment, crash dumps or misconfigured proxy settings.

### 3.6 Resource and liveness controls

- Job body, title, identifier and source-ID lengths are bounded; list limit is clamped.
- Worker manifest, URL, file size and timeout are bounded before spawning.
- Free-space reserves protect the delivery root, worker temp root and mirror cache.
- Timeouts exist at local tunnel, worker, transfer engine, converter, manifest lookup and upstream queries.
- Cleaner sweeps expired artifacts; startup reconciles stale staging and active rows.
- Mirror implements global and per-item backoff, bounded retries, disk pause and prioritisation by cached/active/collection.

**Limits:** admission control is coarse; no global disk reservation or byte quota spans simultaneous jobs; queue length is unbounded; there is no circuit breaker on search adapters; cancellation propagation from browser to worker is not part of the normal model.

## 4. Reliability and consistency properties

### 4.1 Strong points

- **Fail-closed integrity:** malformed manifests, ambiguous selections, size mismatch, digest mismatch, incomplete archives, and invalid converted outputs fail rather than publish.
- **Atomic cutover for big stores:** import into temp, validate, then hard-link; readers do not see partial stores under the expected filename.
- **Idempotent imports:** shard hashing prevents duplicate ingestion of the same input.
- **Explicit intermediate lifecycle:** containing archive is removed before ready and tracked for failure/restart cleanup.
- **Politeness and resumability in mirror:** backoff persists, tasks are re-queued, coverage is computed from verified intersection.
- **Read/write separation:** search reads are side-effect free and cannot reserve or mutate records; job state is isolated.
- **Small remote protocol:** fewer control-plane states than an RPC daemon and no inbound service on the worker.

### 4.2 Known consistency boundaries

- Filesystem state and SQLite rows are not updated in one transaction. Crash between hard-link publish and ready update can leave an unreferenced final file; the next request may see it as existing and verify/reuse it, but orphan accounting is not explicit.
- Job startup marks active rows failed before sweeping staging; it does not reconcile an already-published final file with the failed row unless a later request discovers and validates it.
- Search spans independent snapshots. There is no global snapshot epoch or cross-store read transaction.
- Process-local dedupe and job locks do not coordinate multiple service processes, even if they share SQLite.
- Retention leases live only in process memory; a second process or external deletion ignores them.
- Mirror coverage depends on three independent states (`inventory`, DB rows, cache file); any one missing makes a release appear uncovered even if work was previously done.
- Existing destination reuse is convenience plus later verification, not a transactional claim that the file belongs to the current job.

### 4.3 Restart and crash semantics

| Crash point | Expected after restart | Residual risk |
|---|---|---|
| After row insert, before queue put | Row is marked failed by reconciliation | User sees failed job despite no worker ever starting |
| Mid-transfer | Row marked failed; private staging swept | Remote temp is removed when channel closes; hard kill leaves within 24 h stale sweep |
| After final hard link, before ready update | Row marked failed; final file may exist | Later same request can reuse it; no proactive orphan scan |
| After ready update, before response | Job stays ready and downloadable | UI may require refresh/poll |
| During expiry cleanup after file delete, before row update | Row still says ready but file missing; startup/next request repairs/fails | Short inconsistency window |
| During conversion after derived link, before ready | Source and derived may exist; job failed | Cleanup may not know derived path until next request or legacy sibling sweep |

## 5. Observability

| Signal | Availability | Gap |
|---|---|---|
| HTTP access log | Suppressed by handler | No routine audit trail of who searched or requested what |
| Job state transitions | In persistent row plus some stdout lines | No structured event stream, correlation ID, or latency breakdown across resolve/tunnel/convert |
| Worker progress | Prefixed stderr JSON consumed by local client | Raw worker log is deleted with temp directory after job; only tail appears inside failure text |
| Mirror progress | Operator log plus backoff rows | No built-in metrics endpoint for queue age, retry distribution, or throughput |
| Inventory | Local summary via status route/CLI | Counts overlap across families and are not a single coverage KPI |
| Health | `/meta`, `/status`, job poll, connection mark | No explicit liveness/readiness distinction for worker reachability or store health |
| Errors | API status codes, job error text, console output | Access logging disabled; stack traces go only to stdout on unexpected exceptions |

**Implication:** failures can be reproduced from a retained job row, but fleet-level diagnosis, trend detection and audit are weak by design. A blind review should separate “adequate for a single operator” from “insufficient if devices or operators become untrusted.”

## 6. Test and assurance evidence

### 6.1 Provided evidence

- Unit suites exist for search/query construction, each store adapter, manifest verification, mirror scheduling/backoff, index import idempotence, candidate selection, path/publish helpers, converter validation, job service routes, range serving, cleanup, and worker protocol.
- HTTP integration tests run a real threaded server against temporary stores and temporary delivery roots.
- At least one peer-transfer test uses a loopback tracker, local seeders and a synthetic multi-file fixture.
- Tests use temporary directories and synthetic fixtures; production data is not required for most unit-level behaviours.
- The candidate transport trial ran synthetic loopback scenarios with exact output digest checks, concurrent jobs, timeout/no-peer, seed churn and interruption/retry.

### 6.2 Evidence absent from this pack

- No production network capture, real public-peer measurement, or WAN/NAT/uTP trial is included.
- No load/soak test of many queued jobs, many concurrent clients, deep all-local pagination, or long-running mirror memory is included.
- No fault-injection across every publish/cleanup/restart window is included.
- No adversarial fuzzing of archive/legacy parsers or URL resolver is included.
- No access-control test matrix for cross-client job access is included.
- No cryptographic review of token generation or dependency supply chain is included.
- No proof that the running deployment exactly matches the inspected source tree is included; the working tree is dirty.

## 7. Candidate transport trial — final outcome

A separate session evaluated whether a persistent-daemon peer-transfer engine could replace the current one-shot transport child. The trial closed at **04:22:59 UTC** and its result is treated as **reported evidence**, not independently repeated here.

### What was tested

- A prototype worker speaking the same stdin/stderr/stdout contract to a persistent daemon bound only to loopback for its control API.
- Synthetic random-byte fixtures on loopback: single seed, two seeds, selecting a middle member of a multi-member release, seed churn, worker interruption and retry, two concurrent jobs, and no-peer timeout.
- Exact delivered size and digest checked by the harness; engine and wrapper memory sampled; output leftovers checked.

### What it established

- **Protocol fit:** the same logical request/event/byte contract can be satisfied by a different engine.
- **Correctness:** tested scenarios produced exact bytes and no leftovers after success/timeout.
- **Performance:** no consistent general speed win. The candidate won a short single-seed startup scenario; the incumbent was modestly faster in some multi-seed/churn runs; concurrent aggregate throughput was essentially tied.
- **Memory:** under two concurrent jobs the candidate's shared daemon plus two wrappers used roughly 20 MiB more than two incumbent engine + wrapper pairs.
- **Resume:** the only clear functional gain. A persistent daemon retained partial data across a worker kill and a reattached retry finished substantially faster than a fresh retry; the incumbent is intentionally ephemeral and restarts from zero.
- **Operational cost:** persistent daemon supervision, loopback-only control API hardening, credential/profile persistence, a new peer listen-port allowance, accurate progress mapping, and an abandon/reaper policy for jobs that outlive their local worker.

### Trial verdict and current topology

**Do not switch production on this evidence alone.** If resume becomes a requirement, productionise the alternative behind the existing worker contract and pilot it on one real slow transfer with explicit service supervision, loopback WebUI, stored credentials, firewall port, and cleanup policy. Otherwise keep the one-shot engine.

The trial package and data were removed from the remote node, and the production worker was reported unchanged. Experimental harness, prototype and raw result files remain on the workstation outside this sanitised handover directory as a separate evaluation branch.

## 8. Change and deployment risks

| Risk | Current evidence | Why it matters |
|---|---|---|
| Working tree not clean | Many modified tracked files and untracked runtime UI/service files | “Works on this PC” is not a reproducible release; rollback may be manual |
| Multiple UI trees | Prototype, live source, built page, rollback page | Editing or copying the wrong tree can silently regress wiring or leak synthetic/dev controls |
| Generated page read per request | Root handler loads page from disk | Page-only changes deploy immediately without restart, which can bypass normal release gates |
| Runtime language version drift | Workstation and remote node use their default Python 3; separate optional interpreter environment for one import path | Pickle/behavior dependency changes can differ across sites |
| External tool versions | Peer engine, HTTPS client, converter, DuckDB are external | Parser/output/CLI differences may change correctness or flags without code change |
| Long-running mirror mutates mapping store during service use | Mirror process active at snapshot and uses WAL mapping DB | Search/serving must tolerate concurrent mapping updates; no global snapshot |
| Experimental code beside production | Prototype worker/harness/report in tree | Accidental import or deployment is possible without explicit allowlist/package boundary |
| Environment-dependent bind | Default wildcard, test snapshot loopback | Exposure level differs by launch command; no generated deployment manifest records effective mode |

## 9. Minimum assurance checklist

| Check | Command-free verification idea | Pass condition |
|---|---|---|
| Egress matrix | For each job mode and cache state, observe public socket owners | Only approved origins for each path |
| Cross-client access | Queue from client A; query/fetch ID as client B | Access decision matches intended sharing model |
| Restart at each state | Kill service in queued/resolving/downloading/verifying/converting/ready | Rows, files and UI state match declared semantics |
| Lease versus expiry | Serve slow file across expiry; concurrently clear | Active response completes or fails cleanly; no dangling file |
| URL address-class guard | Redirect and DNS cases to loopback/private/link-local | Rejected before connect, or explicitly accepted and documented |
| Parser limits | Worst-case compression ratio, malformed packages, oversized members | Bounded CPU/RAM/disk; clean child tree |
| Multi-worker disk | Start two maximal jobs under tight free space | Both pass global admission or one fails before writing |
| Mirror crash recovery | Kill between cache link, DB insert, and next candidate | Rerun converges without duplicate or missing coverage |
| Dirty-tree deployment | Rebuild from declared inputs in a clean directory | Same page hash and identical runtime dependencies |
| Observability drill | Force one failure per layer | Operator can identify stage, cause, job ID and cleanup state within one minute |
