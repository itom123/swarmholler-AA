# 03 — Interface and Data Contracts

Routes and field names below are **normalised role names**, not literal production strings. Shapes and semantics preserve the implementation's structure while removing identifying names.

## 1. HTTP surface

| Alias | Method | Input | Output | Side effect / protection |
|---|---|---|---|---|
| `/` | GET, HEAD | None | Self-contained HTML | Reads built page from disk per request; strict CSP; host check |
| `/meta` | GET | None | Name alias, bind/display addresses, port, hostname, concurrency, timeout, retention, active egress mode | Read-only; reveals deployment details to any allowed host |
| `/sources` | GET | None | Aggregate alias plus installed source aliases | Read-only |
| `/search` | GET | `source`, `q`, `title`, `author`, `offset`, `limit` internally fixed to page+1 | Array of raw records, length at most 41 | Read-only; offset clamped; local DB errors mapped to generic 400 |
| `/lookup` | POST | JSON: query/title/author, optional family and type | Array of normalised remote rows | Explicit remote call; may consume credits; D6 equivalent |
| `/queue` | POST | JSON: `mode` + mode fields, optional client token header/body | `202` with public job row | Inserts job; dedupe may return existing job |
| `/jobs` | GET | optional `client`, `limit` (1..100) | `jobs` array | Nonblank client filters to that token; absent/blank returns all recent jobs across clients |
| `/jobs/{id}` | GET | 128-bit hex job ID | Public job row | No client-token check in this lookup |
| `/jobs/{id}/file` | GET, HEAD | Job ID; optional single byte Range | File bytes, MIME guessed from filename; attachment disposition | Lease; completed full delivery extends expiry |
| `/jobs` | DELETE | required nonblank `client` query/header | Clear result | Removes that client's finished rows and unreferenced ready files; active jobs unaffected |
| `/legacy-save` | POST | Legacy save request | Compatibility response | Older explicit-save path retained; not used by current UI job flow |
| `/status` | GET | None | Inventory summary | Read-only; optional maintenances metadata |
| `/direct/{safe-id}` | GET | Strictly shaped local record ID | Local stored file, inline | Only records with a pre-existing local path; not a generic file proxy |

### Common headers and guards

- All responses: `Cache-Control: no-store` on JSON/HTML and `private, no-store` on job files; `X-Content-Type-Options: nosniff`; `Referrer-Policy: no-referrer`; `X-Frame-Options: DENY`.
- Root page CSP: default/connect restricted to self; inline scripts and styles allowed; fonts self/data; images self/data/blob; base URI disabled; frame ancestors none.
- Host header must parse as a bare authority and match the workstation's allowed names or a loopback/private/link-local/non-global IP.
- POST/DELETE require JSON where applicable, a valid Host, and same-origin evidence. `Sec-Fetch-Site`, if present, must be `same-origin` or `none`; `Origin`, if present, must equal the request authority. A missing Origin is accepted.
- JSON bodies must be 1..16,384 bytes and decode to an object. Job inputs are re-validated and bounded.
- Job IDs are 32 lowercase hex characters. The browser generates its client token as 128 random bits encoded as 32 hex characters; the server accepts any 8..64 character value from `[A-Za-z0-9_-]`. A client token scopes list/clear operations only when supplied; it is not checked when reading a job or its file by ID.
- CORS response headers are not used as an authorization mechanism.

### Normalised record shape

| Logical field | Meaning | Notes |
|---|---|---|
| Source code | D1..D7 | D0 is aggregate presentation only |
| Stable key | Adapter-specific ID or digest | May be numeric or namespaced string; mapped to a UI-only render key |
| Title, creator | Display strings | HTML tags are stripped from a small allowlist before UI rendering |
| Year, language, format, type, batch | Display facets | Format also constrains destination extension |
| Content digest | Optional 128-bit content identity | Used for final verification and cross-source dedupe |
| Mapping action | Optional queue capability | Exists only if local mapping, digest, and a file or release locator are all present |
| Alternate action | Optional extraction capability | Requires exact identifier and archive membership context |
| Open action | Optional direct HTTPS capability | Requires an identifier that the open resolver can normalise |
| Local link | Optional direct file path | Only for pre-mirrored local records; served through fixed route |
| External link | Optional outbound link | UI allows only HTTPS or the fixed local route |

### Source behaviour

| Source | Query semantics | Page | Network | Notes |
|---|---|---:|---|---|
| D0 | Federated over installed local adapters; identifier-shaped query may add legacy lookup rows | 40 in UI; backend over-fetches 41 | None | Up to 4 adapters in parallel; interleaved merge; dedupe by digest, then record ID, then source ID |
| D1 | Sharded primary; direct ID or identifier lookup; FTS | Caller-supplied | None | Adapter concatenates each shard in deterministic filename order until limit reached |
| D2 | Baseline FTS or exact digest | Caller-supplied | None | Base adapter only |
| D3 | Secondary relational/FTS lookup | Caller-supplied | None | Separate schema |
| D4 | Tertiary relational/FTS lookup | Caller-supplied | None | Reported candidate hashes are not verified file hashes |
| D5 | FTS or direct ID | Caller-supplied | None | Compact local copy |
| D6 | Explicit gateway query; family defaults to files+journals+metadata, or journals only for identifier-shaped input | Up to 60, no paging | Yes, workstation | Never auto-run on source selection; optional type/family filters; credit notice |
| D7 | Optional local copy | Caller-supplied | None | Exposed only when installed |

## 2. Queue request contract

Three normalised modes:

| Mode | Required inputs | Normalisation | Dedupe key |
|---|---|---|---|
| `file` | Content digest (32 hex), exact mapped source ID; optional title/creators | Lowercase digest; source ID required and bounded to 256 chars | `file + digest + exact source ID` |
| `alternate` | Normalised document identifier, digest (32 hex); optional title | Identifier normalised; digest lowercase; exact lookup must return one row with same digest | `alternate + identifier + digest` |
| `open` | Normalised document identifier; optional title | Identifier syntax checked; control characters and dot path segments rejected | `open + identifier` |

Queue-time rules:

- Title is trimmed and capped at 300 characters; creator list is capped at 300.
- Unknown modes and invalid identifiers fail with a 400-class application error before any row is written.
- An existing row with the same dedupe key in `queued`, `resolving`, `downloading`, `verifying`, `converting`, or `ready` is returned instead of creating a duplicate. A ready row with a missing/invalidised delivery file is skipped.
- The public job row omits server-local source paths. It includes ID, title, mode, status, progress, bytes, speed, ETA, message, error, filename, expiry, delivery count, intermediate byte count and cleanup flag. Ready rows also include the file URL.
- The file URL is attached to the public shape only when a valid delivery path exists.

## 3. Job state machine

| Backend status | UI status | Meaning | Terminal | Notes |
|---|---|---|---|---|
| `queued` | `queued` | Row committed; ID waiting in FIFO | No | No worker slot yet |
| `resolving` | `preparing` | Resolving identifier/mapping/manifest and selecting a member | No | May remain here for metadata or manifest lookup |
| `downloading` | `downloading` | Bytes moving; progress and speed sampling active | No | Percentage capped at 99 while in flight |
| `verifying` | `verifying` | Size/digest check; in alternate mode, archive scan/extraction | No | Indeterminate progress if total unknown |
| `converting` | `converting` | Compatibility conversion | No | Only when source type requires it |
| `ready` | `ready` | Final file validated and published | Yes | Expiry may be set; file GET available |
| `failed` | `failed` | Any exception, timeout, interruption, size/hash mismatch, invalid output | Yes | Error text persisted; job can be retried as a new row |
| `expired` | `expired` / cleared | Retention removed the file; tombstone retained | Yes | File GET returns 410 |

### Startup reconciliation

1. Open job store with WAL, busy timeout 15 s, synchronous NORMAL.
2. Mark all rows in `queued`, `resolving`, `downloading`, `verifying`, `converting` as failed with restart reason and timestamp.
3. Remove any ready alternate row whose recorded path/filename is not the expected final container shape.
4. Fail ready rows whose artifact is a legacy incompatible type, forcing re-request through conversion.
5. For existing ready rows with no expiry, set expiry to readiness/update time + configured retention when retention is positive.
6. Sweep process-owned staging directories; mark tracked intermediates cleared.
7. Start cleaner if retention > 0 and start worker threads.

## 4. Worker wire protocol (production one-shot design)

### 4.1 Transport

A local client launches one SSH process per job using a configured alias, batch mode, strict host-key checking, and a fixed remote argv. The remote command runs an unprivileged interpreter against a fixed worker program. There is no shell interpolation and no listening control port.

### 4.2 Channels

| Channel | Direction | Content | Framing |
|---|---|---|---|
| stdin | local → worker | One JSON request line; optional raw manifest bytes immediately after | Newline-terminated JSON, bounded to 1 MiB; manifest length supplied in JSON |
| stderr | worker → local | Event lines plus ordinary diagnostics | Event lines start with a fixed ASCII prefix followed by compact JSON; non-prefixed diagnostics are retained in a short in-memory tail |
| stdout | worker → local | Completed payload bytes only | Raw bytes; written only after a `complete` event |

### 4.3 Request schema

Peer-assisted request:

```json
{"mode":"peer","index":7,"timeout":1800.0,"manifest_len":51200}
<manifest bytes>
```

HTTPS request (the `.invalid` host is a synthetic reserved example):

```json
{"mode":"https","url":"https://public.example.invalid/path","max_filesize":67108864,"timeout":60.0}
```

Validation:

- Top-level must be an object; mode must be one of the two known values.
- Manifest length must be in `1..67,108,864` bytes. Selection index must be non-negative.
- HTTPS URL must parse with scheme `https`, a hostname, no username/password, and no port or port 443. Maximum file size and timeout must be positive; timeout must be below `10,000,000`.
- Worker rejects invocation if free space at its work root is below 512 MiB.
- Temp directory is created with private permissions; stale directories with the known prefix and owned by the same UID are deleted at startup when older than 24 h.

### 4.4 Event schema

```json
{"event":"progress","done":123456}
{"event":"complete","size":4194304,"status":"200","redirect_url":""}
{"event":"error","kind":"timeout","message":"..."}
```

- `progress` is emitted at about 0.25 s cadence. `done` is current selected-output size and is monotonic only as the file grows.
- `complete` is emitted before stdout bytes begin; `size` is authoritative; HTTPS mode also reports final status and redirect target.
- `error.kind` distinguishes `timeout`, `interrupted`, `transfer`, `worker`, and generic cases by message.
- The local client validates that bytes received equal the reported size, then returns the payload to the caller for higher-level checks.

### 4.5 Exit and cleanup semantics

| Case | Worker behaviour | Local behaviour |
|---|---|---|
| Success | Emit complete, stream file, return 0 | Validate size, close pipes, return payload |
| Timeout | Terminate child, wait 5 s, kill if needed, emit error, return 124 | Raise timeout; mark failed with domain-specific retry hint |
| Signal/disconnect | Same child shutdown in `finally`; private temp dir removed in outer `finally` | Watchdog at `timeout + 10 s` kills SSH; pipe readers exit |
| Child non-zero | Read last log lines, emit transfer error, return 1 | Raise subprocess error |
| Broken stdout pipe | Catch and return 1; temp dir still removed | Record copy error and surface it |
| Missing/symlinked payload | Emit transfer error, return 1 | No file published |

## 5. Peer-assisted manifest and member selection

### 5.1 Manifest verification

- The manifest is accepted only if the transfer engine's listing reports exactly one fingerprint equal to the expected fingerprint.
- Listing order is treated as one-based member order. The selector reads `index`, size, and name sequentially and fails on malformed order or missing size.
- A name-derived digest is only a **candidate**. It becomes a selectable mapping because it is placed in a release/member relation with exact order, size, and extension; final bytes are still hashed after transfer.

### 5.2 Selection precedence

The selector uses the first applicable branch:

1. **Reverse-index mapping:** match expected digest among parsed members; require exactly one match; return its index and size.
2. **Exact normalised member name:** verify manifest fingerprint, regex-match the exact escaped member name and optional parent path, require one match.
3. **Digest-group mapping:** delegate to reverse-index group selection.
4. **Exact source identifier in member path:** escape source ID or explicit file alias, require one matching member and recorded size.
5. Any ambiguity, zero matches, or unverified path fails rather than downloading a whole release.

### 5.3 Transfer options

- Peer mode runs one process per selected file with output name fixed to `payload`, overwrite and auto-renaming disabled, seeding disabled, local peer discovery and link-following disabled, DHT enabled, configurable peer/file limits, and explicit listen/DHT port range.
- Local-only/test fallback restricts the interface to loopback and disables DHT/peer exchange.
- Final destination extension is allowlisted from the record format; unknown formats become `bin`. Path is `$MEDIA_ROOT/<digest>.<safe-ext>`.

## 6. Direct HTTPS resolution and validation

- Identifier normalisation first strips recognised prefix forms, lowercases, validates shape and length, rejects controls and dot-segments.
- Metadata lookup must echo the requested identifier; mismatches fail.
- Candidate URLs come only from records marked available and are deduplicated. At most four candidates are attempted.
- Each fetch uses curl in silent/fail mode, HTTPS only, maximum time equal to remaining deadline, maximum file size, and an explicit output path. Redirect status is reported by curl; the caller validates every next URL and repeats, up to five hops.
- Before publish, a quick structural check requires a magic header and a valid-looking trailer; an external validator runs when installed.
- File size never exceeds the configured maximum; free space must cover maximum size plus 128 MiB.
- A successful candidate is mode-restricted, hard-linked to a deterministic target, and returned. Failures continue to the next candidate; the last error is reported if none succeeds.

## 7. Alternate extraction contract

1. Resolve identifier to exactly one index row whose digest matches the requested digest.
2. Locate containing release and exactly one archive member; fingerprint-check the manifest.
3. Transfer only that archive through the same tunnel client; verify expected size.
4. Register the archive as an intermediate before transfer.
5. Scan members in memory without using member names as paths. Identify a member whose initial bytes look like the expected container and whose full digest matches.
6. Stream only that member to a fixed private path, verify digest again, mode-restrict, hard-link to the final path.
7. Remove the source staging directory; `ready` cleanup records the archive size and cleanup timestamp.
8. If interrupted or failed, JobManager's `finally` and startup sweep remove tracked staging archives.

## 8. Delivery, ranges, and retention contract

- A file GET requires an existing job row and a validated delivery path inside the media root. Symlinks and non-files are rejected.
- `HEAD` returns the same headers without bytes. `GET` supports zero or one `bytes=` range, including open-ended and suffix forms. A present Range header must parse as one supported, satisfiable range; multiple, malformed, out-of-bounds, or zero-length-file ranges return 416 with `Content-Range: bytes */size`.
- Active responses increment an in-memory serving count. Cleanup skips paths with positive count.
- A completed full transmission calls release with `completed=true`; this increments delivery count and resets expiry to now + retention. Partial/aborted transmissions release without extending.
- If the file is already gone, the status code is 410. If still active, 409. Missing job is 404.
- Cleaner runs every 60 s by default. It sweeps expired rows, staging leftovers, and old legacy siblings; terminal history is pruned beyond a bounded recent set.

## 9. Cross-boundary invariants to test

| Invariant | Fastest falsification |
|---|---|
| No unverified final file becomes downloadable | Force digest mismatch after transfer; assert no final path and no ready state |
| No whole-release fallback on ambiguous selector | Create two members matching selection; assert error before transfer |
| No archive member name escapes media root | Craft traversal names plus one digest-matching member; assert fixed output name only |
| No in-flight job survives restart as runnable | Kill service in each state; assert all nonterminal rows become failed and queue is empty |
| No expired file is served | Force expired row with file still on disk; assert 410 and sweep removes file |
| No active file is swept mid-response | Hold a slow range/full read past expiry; assert file remains until lease release |
| Worker stdout carries only payload | Inject diagnostic text on stdout before complete; local parser must reject length mismatch or framing violation |
| Job dedupe is stable inside one process | Submit same normalised request concurrently from several threads; assert one active row |
| Cleanup survives error and timeout | Kill child with partial output; assert temp directory absent and no child remains |
| All-local pagination is deterministic | Query several adapters with overlapping and missing identifiers at deep offsets; inspect duplicates and page gaps |
