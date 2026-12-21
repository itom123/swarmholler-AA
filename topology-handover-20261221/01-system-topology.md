# 01 — As-Built System Topology

**Snapshot:** 2026-12-21 after 04:22:59 UTC  
**Alias:** Target System  
**Normative note:** this is a sanitised structural description. Component IDs are stable handles for review; they are not real file, process, service, or database names.

## 1. One-page model

Target System is a **two-site, single-operator deployment** with a local-first read path and an explicitly remotely executed payload path.

- **Workstation side:** one Python service process hosts a threaded HTTP server, a search-federation layer, a persistent job registry, a bounded in-process worker pool, a retention cleaner, and local post-processing. It serves one self-contained browser page.
- **Remote node:** an unprivileged account runs a **one-shot worker per transfer/HTTP resource**, launched over SSH. A peer-assisted job uses one invocation; a direct-file job uses one invocation for metadata and up to several for candidate resources and redirects. The local side writes a request and optional manifest to the worker's stdin, reads JSON progress events from stderr, and reads the selected payload bytes from stdout. The worker owns no control socket.
- **Storage:** separate SQLite stores hold searchable index families, reverse mappings, identifier lookups, and operational job state. Large immutable manifests, imported source shards, staging files, and delivered artifacts live on the filesystem.
- **Background work:** mirroring, importing, mapping, and index building are separate out-of-band processes. They are not scheduled by the HTTP service.
- **Remote lookup:** an explicit user-triggered path calls a remote metadata gateway directly from the workstation and may consume account credit.
- **UI:** a React/Vite/Tailwind single-page build, including a WebGL glass component kit, is compiled to one self-contained HTML file and copied over the service's static entry point. An older rollback page and a synthetic design prototype coexist in the tree.

The main review question is not what the records are, but whether this decomposition maintains **integrity, isolation, liveness, and operability** across the boundaries below.

## 2. Context diagram

```mermaid
flowchart LR
  subgraph LAN["Private LAN trust zone"]
    C["LAN browser / phone / tablet"]
  end

  subgraph WS["Operator workstation"]
    H["C01 HTTP edge + static UI"]
    S["C02 Local search federation"]
    J["C04–C07 Job API, manager, resolver, tunnel client"]
    P["C14 Local post-processing"]
    D[("Local index, mapping and job stores")]
    M["C15 Out-of-band ingest / mirror / mapping tools"]
  end

  subgraph RN["Remote Linux node"]
    W["C17 One-shot worker, unprivileged"]
    E["C18/C19 Peer transfer engine / HTTPS fetcher"]
  end

  XM["External metadata gateway"]
  XR["Archival replay source"]
  XP["Public peer network and content hosts"]

  C -->|"HTTP; no user accounts"| H
  H --> S
  H --> J
  S -->|"read-only"| D
  J -->|"read; job writes"| D
  J -->|"SSH per job/resource: stdin / stderr / stdout"| W
  W --> E
  E -->|"peer-assisted transport"| XP
  E -->|"HTTPS"| XP
  H -->|"explicit remote lookup; workstation egress"| XM
  M -->|"mirror / replay metadata"| XR
  M -->|"writes indexes"| D
  J -->|"local files"| P
  P -->|"derived artifact"| D
```

### Egress split that matters

| Path | Public-network origin | Evidence in architecture |
|---|---|---|
| User-triggered remote metadata lookup | Workstation | Remote gateway client runs in the workstation process |
| Background manifest mirror / archive replay | Workstation | Maintenance process fetches replay metadata directly |
| Uncached manifest lookup triggered by a queued file | Workstation metadata path | Job README notes cached-manifest lookup uses the metadata path; only payload transfer is guaranteed through the worker |
| Peer-assisted payload transfer | Remote worker | Local client sends manifest and selection to worker; worker streams completed payload back |
| Direct HTTPS payload retrieval and its metadata resolution | Remote worker when tunnel enabled | Worker client performs both resolution request and HTTPS file fetch through the worker |

**Architectural consequence:** “payload egress is remote” is a stronger guarantee than “all egress is remote.” A reviewer should test wording, configuration defaults, fallback branches, and any cache-miss path against this matrix.

## 3. Container and component topology

```mermaid
flowchart TB
  subgraph CLIENT["LAN client zone"]
    SPA["C00 Single-page UI<br/>adapter, polling, local client token"]
  end

  subgraph LOCAL["Workstation process boundary"]
    HTTP["C01 HTTP edge<br/>ThreadingHTTPServer + handlers"]
    FED["C02 Federation<br/>all-local fan-out, merge, hydrate"]
    RA["C03 Remote lookup adapter"]
    API["C04 Job submission/list/clear API"]
    JM["C05 JobManager<br/>RLock, queue.Queue, 2 workers"]
    RES["C06 Resolver + selector<br/>manifest fingerprint, file index, size"]
    TUN["C07 Tunnel client<br/>request writer, stderr reader, stdout receiver"]
    CLEAN["C13 Cleaner/lease manager<br/>retention, staging and legacy sweeps"]
    POST["C14 Local post-processing<br/>container validation + derivation"]
    SRVFILE["C01 Delivery file handler<br/>HEAD/GET/Range + lease"]
    ING["C15 Out-of-band maintenance<br/>mirror, import, map, inventory"]
    UIB["C16 UI build + rollback tree"]
  end

  subgraph STORES["Local storage"]
    IDX[("C08 Search index families")]
    MAP[("C09 Reverse index + manifest cache")]
    AUX[("C10 Identifier / membership stores")]
    JOBS[("C11 Job state store, WAL")]
    FS[("C12 Media root<br/>staging, final, derived, quarantine")]
  end

  subgraph REMOTE["Remote worker node"]
    WK["C17 One-shot worker"]
    ARIA["C18 aria2c child"]
    CURL["C19 curl child"]
  end

  EXT1["Remote metadata gateway"]
  EXT2["Archive replay / public hosts / peers"]

  SPA -->|"IF-01 HTTP"| HTTP
  HTTP --> FED
  HTTP --> API
  HTTP --> RA
  HTTP --> SRVFILE
  FED -->|"IF-05 read-only"| IDX
  FED --> MAP
  FED --> AUX
  API --> JM
  JM --> JOBS
  JM --> RES
  RES --> MAP
  RES --> FS
  JM --> TUN
  TUN -->|"IF-02 SSH channel"| WK
  WK --> ARIA
  WK --> CURL
  ARIA --> EXT2
  CURL --> EXT2
  RA --> EXT1
  JM --> POST
  POST --> FS
  SRVFILE --> FS
  CLEAN --> JOBS
  CLEAN --> FS
  ING --> STORES
  ING --> FS
  UIB -->|"copies one self-contained HTML"| HTTP
```

### Component responsibilities

| ID | Component | Runtime / multiplicity | Responsibilities | Persistent state | Main failure surface |
|---|---|---|---|---|---|
| C00 | Browser UI | One tab per client; many devices | Source selection, search, pagination, queueing, polling, connection mark, save-file handoff | Browser localStorage client token and UI state | Stale/aborted requests, polling gaps, token loss, browser storage disabled |
| C01 | HTTP edge and delivery handler | One listening socket, thread per request | Host allowlist, same-origin check, static page, CSP, JSON helpers, route dispatch, Range parsing, lease-based file serving | None | Header parsing, origin assumptions, no TLS/auth, path or header edge cases; lease/expiry races |
| C02 | Search federation | In-process, up to four adapter threads for all-local queries | Select installed adapters, all-local fan-out, interleave and deduplicate, page slicing, attach mapping metadata | None | Unstable global ordering, adapter inconsistency, long queries, dedupe collisions |
| C03 | Remote lookup adapter | In-process, up to three family calls in parallel | Build constrained query, send bearer credential, normalise rows, never promote noisy candidate identifiers to download selectors | Credential in env or user-home file | Credit use, query disclosure, upstream errors, candidate-identifier ambiguity |
| C04 | Job API | In-process | Validate JSON, normalise three job modes, queue and list jobs, clear finished jobs | Writes job state | Omitted client filter lists all jobs; read-by-ID/file require no client token; body limits |
| C05 | JobManager | One object with `RLock`; default two worker threads; one FIFO queue | Deduplicate active/ready jobs, persist transitions, rate/detail updates, schedule work, enforce retention metadata | Job state store in WAL mode | Restart loses in-flight execution, cross-process races, unbounded queue, head-of-line blocking |
| C06 | Resolver / selector | Worker-thread call stack | Resolve digest/source to one release, verify manifest fingerprint, select exactly one member with expected size and digest, choose destination | Reads mappings; temp staging | Ambiguous mappings, stale manifests, parse assumptions, TOCTOU before worker use |
| C07 | Tunnel client | Threads per active job: caller, stdout receiver, watchdog | Serialise stdin request, concurrently drain stderr and stdout, map events, enforce outer timeout | Staging output only | Pipe deadlock avoidance, timeout boundary, cleanup on abrupt channel loss |
| C08 | Search index families D1–D5 and optional D7 | One or more SQLite/FTS stores, read-only during serving | Different ingestion histories and schemas behind common record-shaped adapters | Immutable or normally read-only | Missing optional stores, schema drift, query-timeout inconsistency |
| C09 | Reverse index + manifest cache | One SQLite mapping store plus files | Digest-to-release/member candidates; manifest fingerprint verification before indexing | WAL-capable mapping store, mirrored manifest files | Partial mirror, candidate-from-name versus proven bytes, cache/index divergence |
| C10 | Identifier / membership stores | SQLite lookup stores plus pinned inventory | Fast identifier membership and legacy lookup joins | Read-mostly | Duplicate/conflicting identifiers, stale snapshot |
| C11 | Job state store | SQLite, WAL, busy timeout 15 s, connect timeout 30 s | Store params, status, counters, paths, errors, timestamps, lease/retention metadata | Durable rows | In-memory queue not reconstructed; multiple processes would share DB without shared lock |
| C12 | Media root | Local filesystem | Private staging, manifest-derived names, final files, derived outputs, sweeper state | Files and directories | Cross-device links, reserved names, symlink races, quota exhaustion |
| C13 | Cleaner / lease manager | One daemon thread if retention enabled; in-memory serving map | Expire ready files, protect active responses, sweep interrupted staging and legacy siblings | Timestamps in job store | Clock/lease races, crash before persisted expiry, process death dropping lease state |
| C14 | Local post-processing | Subprocess per conversion; optional feature | Detect legacy wrapper types, invoke external converter with isolated config, validate derived container, publish beside source | Derived file in media root | Converter absence, parser attack surface, timeout/kill tree, fallback copy not atomic |
| C15 | Maintenance tools | Separate CLI processes; some long-running | Bootstrap pinned inputs, verify hashes, mirror manifests with rate limiting/backoff, index members, import sharded indexes atomically, map identity to release, report inventory | All stores and raw spools | Duplicate schedulers, lock scope, long-run drift, source availability, disk pressure |
| C16 | UI build / rollback | Node build tool; not part of Python runtime | Type-check and bundle design-derived source plus production adapter into one HTML file; retain previous pre-redesign page for rollback | Built HTML and backup HTML | Built artifact vs source drift, dirty build, old and new surfaces accidentally mixed |
| C17 | Remote worker | One Python process per job, unprivileged Linux account | Parse one request line, optionally read raw manifest bytes, create private temp dir, run one child, emit JSON events on stderr, stream payload on stdout, always clean up | None after job; 24 h orphan sweep | Protocol desync, child kill tree, disk pressure, URL validation gaps, stderr/stdout corruption |
| C18 | Remote peer transfer engine | One `aria2c` child per peer job | Peer/tracker/DHT discovery, selected-member transfer, no seeding | Private temp only | Parser/runtime defects, orphan process, bandwidth/disk use |
| C19 | Remote HTTPS fetch engine | One `curl` child per HTTP request | HTTPS fetch, status and redirect reporting, time/size caps | Private temp only | Redirect/DNS address class, parser/runtime defects, orphan process |
| C20 | Candidate persistent-daemon transport | Benchmark harness plus alternate worker prototype | Protocol-fit and resume experiment; not wired into runtime | Workspace evidence only | Accidental deployment; lifecycle/reaper/security work not productionised |

## 4. Trust boundaries

```mermaid
flowchart LR
  TB0["LAN clients"] -->|"TB1 plaintext HTTP, unauthenticated"| LOCAL["Workstation service"]
  LOCAL -->|"TB2 authenticated SSH, argv-constrained command"| WORKER["Remote unprivileged worker"]
  WORKER -->|"TB3 untrusted peer and HTTP data"| PUBLIC["Public network"]
  METADATA["Upstream metadata / redirects"] -->|"TB4 provider-controlled URLs"| FETCH["HTTPS fetch path"]
  MANIFEST["Manifests, containers, archives"] -->|"TB5 attacker-controlled bytes"| PARSERS["Selectors, extractors, converter"]
  OPS["Same-user maintenance scripts"] -->|"TB6 local write authority"| STORES["Stores + filesystem"]
```

### TB1 — LAN client to workstation HTTP service

- HTTP is plaintext; there are no user accounts.
- Mutations require JSON, a valid `Host`, and same-origin signals. `Sec-Fetch-Site` is checked when present; `Origin`, when present, must match the request authority. Requests without `Origin` are accepted.
- Host allowlisting accepts local machine names, loopback, private, link-local, and non-global IP literals. It is a DNS-rebinding / wrong-authority control, not authentication.
- A browser-generated 128-bit client token is used to scope job listings. The list route treats the filter as optional: an omitted or blank token returns all recent jobs, including ready file URLs. Read-by-ID and file routes do not check the token.
- The service returns a strict self-only CSP; inline scripts/styles are allowed because the build is self-contained.

**Review stance:** treat the LAN as a trust boundary, not as an authenticated zone. Determine whether the stated operating model truly excludes untrusted devices or whether queue/file access needs explicit authorization.

### TB2 — Workstation to remote worker

- The local side invokes SSH with batch mode, strict host-key checking, a connect timeout, a configured alias, and a fixed remote argv. It does not send a shell script.
- SSH provides confidentiality and host authentication. The worker runs as an unprivileged account and creates a private temporary directory per job.
- The worker exposes no listening control port. Its control plane is the lifetime of stdin/stderr/stdout.
- The local side has its own watchdog at `timeout + 10 s`; the worker has the requested timeout and terminates its child on signal, timeout, or channel failure.

**Review stance:** the boundary is simple and small, but correctness depends on both sides retaining the same implicit protocol version and kill semantics.

### TB3 / TB4 — Public network and provider-controlled URLs

- Peer-assisted jobs pass through a manifest fingerprint check and then a transfer engine with DHT/LPD/peer-exchange settings, a selected member, output renaming disabled, and receive-side size plus digest verification.
- Direct HTTPS jobs accept only syntactically valid `https` URLs with no userinfo and default/explicit 443. Redirects are followed up to five times by re-entering the same validation routine.
- The fetch URL is commonly supplied by remote metadata. Validation checks syntax, not resolved address class. DNS rebinding and redirects to loopback/private/link-local addresses are therefore plausible review hypotheses, not established findings.

**Review stance:** separate “cannot fetch cleartext or file URLs” from “cannot reach sensitive internal HTTPS endpoints.”

### TB5 — Untrusted manifests, archives, and legacy containers

- Manifest order and fingerprint are parsed from the transfer engine's listing; a malformed or mismatched listing aborts.
- Member names from an untrusted archive are **not** used as output paths. The extractor scans content, identifies a member by digest, and writes to a fixed private path.
- Filename extensions used for final paths are allowlisted or reduced to a safe default. Job file paths must resolve inside the media root, must not be symlinks, and must exist as regular files.
- The optional local converter is a complex parser invoked on untrusted input. Its configuration directory is isolated per conversion, but it is not described as an OS sandbox.

**Review stance:** inspect parser resource bounds, decompression ratios, child-process trees, and whether every publishing branch applies the same symlink/hardlink checks.

### TB6 — Same-user maintenance authority

- Maintenance tools can write the index, mapping, manifest cache, and raw spool stores directly. They share the operator's OS authority.
- Locks use non-blocking OS file locks where implemented. Index builders publish by writing a fresh store in a temporary directory and hard-linking it into place after validation.
- The HTTP service reads these stores concurrently but has no cross-store transaction with maintenance writers.

**Review stance:** the major risk is not network reachability but snapshot skew, duplicated operator runs, disk exhaustion, and “latest file wins” ambiguity during publication.

## 5. Deployment topology

```mermaid
flowchart TB
  subgraph WSHOST["Workstation"]
    WEBPID["Python service process<br/>HTTP threads + 2 job workers + cleaner"]
    MIRPID["Long-running mirror process"]
    IDXPID["Occasional importer / mapper"]
    TREE["Source + build trees<br/>live UI, prototype, rollback page"]
  end

  subgraph RHOST["Remote Linux node"]
    SSHD["SSH daemon"]
    ONESHOT["worker child per active job<br/>private temp dir"]
  end

  BROWSER["LAN browser devices"]

  BROWSER -->|"HTTP"| WEBPID
  WEBPID -->|"SQLite read/write"| DISK[("Workstation storage")]
  WEBPID -->|"SSH stdin/stdout/stderr"| SSHD
  SSHD --> ONESHOT
  MIRPID --> DISK
  IDXPID --> DISK
  TREE -->|"copied static page"| WEBPID
```

| Plane | Location | Lifetime | Notes |
|---|---|---|---|
| UI request plane | Workstation HTTP threads | Per request | Static page read from disk on every root GET; no restart needed for page-only rebuild |
| Search compute | Workstation threads | Per query | All-local fan-out capped at four threads; single-source calls run in request thread |
| Queue execution | Workstation job threads | Process lifetime | Default two workers; FIFO in-memory queue; state persisted around execution |
| Payload transfer | Remote one-shot child | Per job | No resident transfer daemon in production |
| Cleanup | Workstation cleaner thread plus per-job `finally` blocks | Periodic / per job | Retention defaults to 24 h; `0` disables time cleanup; immediate staging cleanup still applies |
| Metadata mirroring | Workstation maintenance process | Hours to days | Two transient workers, request spacing, persistent backoff, disk reserve; can outlive an interactive session |
| Ingestion | Workstation CLI invocation | Per shard/table | Explicit operator run; not HTTP-triggered |
| UI build | Developer/operator workstation | On demand | Separate toolchain; output is copied, not served from build directory |

## 6. Search topology

### 6.1 Source model

| UI alias | Kind | Path | Notes |
|---|---|---|---|
| D0 | Aggregate local | Federation over all installed D1–D5 and D7 | Default; up to four queries in parallel; merge and dedupe; UI slices to 40 |
| D1 | Local | Sharded primary catalog adapter | May consist of a base store plus one immutable store per imported shard |
| D2 | Local | Baseline catalog adapter | Read-only; joined to release mapping when available |
| D3 | Local | Secondary catalog adapter | Separate schema/import path |
| D4 | Local | Tertiary catalog adapter | Separate schema/import path |
| D5 | Local | Compact identifier/title catalog | FTS and direct lookup |
| D6 | Remote | Explicit metadata gateway call | Not run on load or source switch; up to 60 rows; optional family/format filters; may use account credit |
| D7 | Optional local | Private mirrored collection adapter | Only exposed when its store is installed; local file link route |

### 6.2 Query pipeline

1. C00 normalises text and sends source, query, optional title/author, pagination, and D6 filters.
2. C01 validates headers and passes a local read to C02 or a D6 call to C03.
3. C02 loads only installed adapters. D0 fans out with a four-thread pool; single-source mode calls one adapter.
4. Each adapter converts literal words into a field-aware FTS expression. Identifier-shaped queries may take exact-match branches.
5. C02 merges per-adapter streams in a round-robin fashion and drops later rows whose digest, record ID, or source ID was already seen.
6. Hydration attaches release mapping information and any direct local link to each result.
7. The UI adapter maps raw rows to an anonymous UI record shape and exposes only supported actions.

### 6.3 Structural properties and tensions

- Search is **stateless and read-only** at request time; no search result is a reservation.
- All-local pagination is emulated by over-fetching `limit + offset` from each adapter and slicing after merge. This avoids per-source offsets but repeats more work on deep pages and depends on deterministic adapter order.
- Single-source pagination forwards offset directly. Adapter behaviour is therefore not uniform between D0 and D1–D5.
- D0 does not provide a globally ranked merge: it interleaves adapter order. That is an explicit consistency trade-off to review.
- D6 is the only remote search source. Its display labels, collection options, urgency colouring, and credit notice are distinct from local sources.
- D6 results are not download authority by themselves. Candidate identifiers from upstream can be noisy; only a locally established mapping or direct open-file path creates a supported action.

## 7. Job and payload topology

### 7.1 Job modes

| Mode alias | Resolution | Payload path | Local completion |
|---|---|---|---|
| `File` | Digest + exact source ID → one mapped release | Manifest verified; one member selected; peer-assisted transfer normally through worker | Size/digest check, safe destination, publish, optional compatibility conversion |
| `Alternate` | Exact identifier resolves to one containing archive member with known digest | Peer-assisted transfer of the containing archive through worker | Scan archive in place, extract only digest-matched member to fixed path, verify, delete archive before ready |
| `Open file` | Remote metadata resolution identifies candidates; first usable one wins | HTTPS metadata plus up to four candidate payload fetches, normally through worker | Bounded size, structural container validation, optional external validator, publish |

### 7.2 Scheduler and dedupe

- A job is inserted as `queued` only after input normalisation and a bounded client-ID check.
- Dedupe key is mode-specific and content/exact-source based. Existing rows in active or ready states are returned before creating a new row. A `ready` row whose final file is missing is ignored so it can be recreated.
- Job listing is client-filtered only when a nonblank valid client value is supplied. With no value, the query has no client predicate and returns the most recent jobs across all clients, including their IDs and ready file links.
- The in-memory queue receives the new job ID only after the database commit. Two threads cannot both submit under the same process `RLock`.
- The queue is unbounded and has no priority or fair-share policy. Default execution concurrency is two; a long transfer occupies a worker slot until completion or timeout.
- State updates are persisted, but the queue itself is **not rehydrated**. At startup, every nonterminal row is marked failed, stale staging is swept, and legacy deliverables are rejected. Persistence means history and retention survive; it does not mean in-flight jobs resume.

### 7.3 Progress and ETA

- Worker events supply completed bytes every roughly 0.25 s. For HTTPS, the worker polls current output size; the total may remain unknown.
- JobManager throttles writes to about four per second unless status or message changes.
- Throughput uses a warm-up period and a sliding sample; ETA is suppressed while stalled or unknown.
- For peer-assisted transfers, the timeout budget is `max(configured_timeout, 300 s + 60 s × ceil(size/MiB))`; HTTPS transfers keep the plain configured timeout.

### 7.4 Completion, retention and restart

```mermaid
stateDiagram-v2
  [*] --> queued
  queued --> resolving
  resolving --> downloading
  resolving --> failed
  downloading --> verifying
  downloading --> failed
  verifying --> converting
  verifying --> failed
  converting --> ready
  converting --> failed
  verifying --> ready: no conversion needed
  ready --> expired: retention elapsed
  ready --> ready: completed delivery extends expiry
  failed --> [*]
  expired --> [*]
```

- A successful transfer writes into a private staging directory under the media root. Final publication uses a hard link from the verified staging file to a deterministic path; conversion has a fallback copy path.
- The extraction path deliberately publishes the digest-matched member, not the containing archive. The large source archive is registered as an intermediate and removed before ready, on failure, on restart sweep, and when retention is disabled.
- `ready` sets an expiry only when retention is positive. A completed device delivery resets the clock. Active responses hold an in-memory lease that the cleaner checks.
- Expired rows remain as tombstones; their file URL returns `410`. The cleaner keeps at most 500 recent terminal/active rows when pruning old terminal history.
- Startup marks interrupted jobs failed; it does not attempt to reattach a remote child, and the current production worker deliberately deletes its staging directory on channel loss.

## 8. UI topology

| Surface | Role | Relationship to production |
|---|---|---|
| Design prototype | Synthetic, self-contained page with preview switches and fake records | Review/design artifact; not served by the service |
| Production UI source | Design-derived React source plus a hand-written live adapter | Build input; adapter is the only production wiring layer |
| Live built page | One minified HTML with bundled scripts, styles, fonts and WebGL glass assets | Copied over the service's static entry point; served with strict self-only CSP |
| Rollback page | Copy of the previous non-glass page | Manual rollback only |
| Experimental transport harness | Benchmark scripts, alternate worker prototype, raw results | Isolated evidence branch; not imported by runtime |

### UI state and polling

- The page exposes D0–D7, with D6 visibly distinct and D7 conditional.
- The “Searched” state is lit only when displayed results correspond exactly to the current normalised form key; changing a field resets it, while paging retains it.
- Search requests are abortable and sequence-guarded. Jobs are polled every 700 ms while active and every 5 s otherwise. A failed poll flips the connection mark offline; any later success restores it.
- The client token is randomly generated and stored in localStorage; if storage is unavailable, it remains in memory. It identifies a browser queue, not a person.
- Queueing returns either a new or an existing job. The UI renders action notes, a queued ring, toasts, Download cards, a sticky download chip, and eight normalised states: `queued`, `preparing`, `downloading`, `verifying`, `converting`, `ready`, `failed`, `expired`.
- In the adapter, backend `resolving` maps to UI `preparing`; backend expiry is shown as cleared/removed.

### Build and deploy seam

- The design source contains a synthetic demo service; the live build excludes prototype code and replaces it with the real adapter.
- The live adapter maps service routes to four core calls: sources, search, queue, jobs. Clear-finished is additive.
- The Python server reads the built page from disk on each root GET. A page-only deploy needs no service restart; Python changes do.
- There is no automated release pipeline evidenced in this snapshot. The working tree contains uncommitted runtime, UI, benchmark, and report files.

## 9. Data and maintenance topology

```mermaid
flowchart LR
  INP["Pinned exports / manifests / bundles"] --> FETCH["Fetch + hash verify"]
  FETCH --> RAW[("Raw spools and manifest cache")]
  RAW --> IMPORT["Atomic shard / table importers"]
  RAW --> REV["Reverse member indexer"]
  RAW --> SEED["Identity-to-release mappers"]
  IMPORT --> IDX[("Search index families")]
  REV --> MAP[("Reverse mapping store")]
  SEED --> MAP
  META["Legacy lookup snapshots"] --> AUX[("Identifier membership stores")]
  AUX --> SEARCH["Federation + hydration"]
  IDX --> SEARCH
  MAP --> SEARCH
  SEARCH --> QUEUE["Job queue"]
  QUEUE --> MEDIA[("Media root")]
```

### 9.1 Logical store catalogue

| Alias | Shape | Writer | Reader | Primary integrity mechanism |
|---|---|---|---|---|
| S-D1 | Base store plus one immutable SQLite/FTS store per imported shard | Out-of-band shard importer | D1 adapter | Input SHA-256 idempotence, build in temp dir, FTS integrity check, hard-link publish |
| S-D2 | Baseline SQLite/FTS store | Baseline builder | D2 adapter and final digest check | Pinned Parquet hashes, DuckDB import, FTS |
| S-D3 | Secondary relational/FTS store | Bulk importer | D3 adapter | Deterministic import from compressed table exports |
| S-D4 | Tertiary relational/FTS store | Bulk importer | D4 adapter | Deterministic import; candidate-reporting hashes are explicitly not treated as verified |
| S-D5 | Compact identifier/title store | Snapshot builder/importer | D5 adapter | Fingerprint lookup, strict identifier normalisation |
| S-D7 | Optional local mirrored store | Local mirror builder | D7 adapter | Imported from operator-managed files |
| S-X1 | Reverse mapping of digest → release/member candidates | Archive-map builder/mirror | Selector, federation hydration | Manifest fingerprint check before indexing; final bytes re-checked |
| S-X2 | Manifest file cache | Mirror/on-demand fetch | Selector | Filename is fingerprint; parsed fingerprint must match; backups/backoff in mapping store |
| S-X3 | Identifier membership and lookup snapshots | Snapshot builders | Federation, enrichment, legacy retrieval | Dedup/unique lookup rules; exact-match joins |
| S-J1 | Operational job rows and retention metadata | JobManager | JobManager, cleaner, API | Transactions, WAL, busy timeout, process lock |
| S-F1 | Media root | Retrieval, extraction, conversion, cleaner | Delivery server, post-processing | Private staging, containment checks, digest/size, hard-link publish |

### 9.2 Out-of-band pipelines

1. **Baseline build:** download pinned tabular shards, verify published hashes, import through DuckDB into SQLite/FTS.
2. **Bulk table import:** selected compressed metadata tables are acquired, verified/read member-by-member, and loaded into their domain stores; mapping scripts join only exact, unambiguous identities.
3. **Sharded primary import:** lock prevents concurrent sync; one shard is fetched into its own folder, size is checked, every gzip member is read to EOF, free-space thresholds are enforced, import runs in a background worker while the next shard downloads, and each finished store is published atomically.
4. **Manifest mirror:** pinned inventory is validated; cached local manifests are linked into canonical fingerprint names; rate-limited workers fetch missing metadata from an archive replay source, verify fingerprint, insert release/member rows transactionally, persist per-item and global backoff, retry bounded times, and pause under a disk reserve.
5. **Optional bundle import:** stream a large archive with a separate archive-parser interpreter, intersect v1 fingerprints with the pinned inventory, ignore archive paths/scripts, validate published digest, and reuse the same mapping publisher.
6. **Mapping to releases:** joins use exact identities, collection context, and explicit ambiguity handling; a reported hash alone is insufficient where collisions or duplicate filenames exist.
7. **Inventory:** local-only summary reads store metadata, counts and status; used by operator and status route.

## 10. Invariants the architecture tries to preserve

1. **No final file before verification:** a result becomes deliverable only after expected size and digest verification (or structural validation for direct HTTPS objects).
2. **One release/member selected:** ambiguous matches fail closed rather than downloading a whole release.
3. **Untrusted names never become output paths:** content-derived identifiers and allowlisted extensions name final artifacts; archive member paths are ignored.
4. **Containing archives are never delivered as the final alternate artifact:** the matched member is published, the archive is removed before ready.
5. **Single writer inside one process:** JobManager uses an `RLock`; job state transitions and dedupe happen inside it.
6. **Atomic index publication:** major importers build in temporary directories and publish finished stores via hard link.
7. **Remote worker is ephemeral:** private temp directory per job, child killed on every exit path, no control port, stale sweep at startup.
8. **Bounded inputs at the edge:** JSON body, URL list length, query page sizes, manifest bytes, download size, timeout, range formatting and path containment are validated or capped.
9. **Read-only serving:** search connections use read-only/immutable where possible; only job state is normally written by the service.
10. **Retention is opt-in for expiry, mandatory for intermediates:** staging archives are removed immediately even when final-file retention is disabled.

## 11. Current state after the referenced session

| Observation | Structural significance |
|---|---|
| Local service is listening only on loopback at snapshot | Local UI test state, not evidence of LAN exposure or absence of a LAN deployment path |
| Manifest mirror process is still active | Index coverage is a moving target; candidates may be ahead of or behind the mapping store |
| Candidate persistent-daemon transport completed a synthetic benchmark | Demonstrates an alternate lifecycle with resume-after-interruption, but is not wired into service or worker client |
| Candidate trial reported no general throughput advantage, +~20 MiB under two-job load, and extra security/ops work | Current one-shot worker remains the justified default; resume should be treated as a new durability feature, not an engine swap |
| Trial package and data were removed; production worker unchanged | No live alternate control plane should be present |
| Working tree is dirty and contains both live and experimental trees | Release provenance and “what is actually deployed” are currently weaker than the code-level invariants |

## 12. Architecture assessment hooks

### What is structurally strong

- Clear request, control and payload boundaries with a deliberately tiny remote worker protocol.
- Content-addressed publication and repeated verification rather than trusting names.
- Read-only search path separated from mutable job state.
- Atomic shard publication and idempotent import tied to source hashes.
- Defensive filesystem choices: private staging, symlink rejection, containment checks, fixed output names.
- UI adapter boundary keeps presentation names anonymous and limits production wiring to a small surface.

### Where risk concentrates

| Concentration | Why it deserves review |
|---|---|
| Egress claims versus fallback paths | The worker isolates payload peers, but metadata, uncached manifest lookup, and maintenance remain workstation-egress paths |
| Trusting provider-selected HTTPS URLs | Syntax validation does not prove public-address reachability or prevent DNS/redirect abuse |
| LAN access without identities | Host/Origin checks stop browser cross-site abuse, not a reachable LAN peer; omitting the optional client filter enumerates recent jobs and ready file links |
| Queue durability semantics | Rows persist, but in-flight work is explicitly failed on restart; operator/UI wording must not imply resumability |
| Multi-process and lease races | Process-local locks do not coordinate multiple service instances; cleaner leases are in-memory |
| Federation consistency | Interleaved merge, over-fetch pagination, dedupe keys, and differing adapter timeouts can produce non-obvious semantics |
| Parser and child-process boundaries | Archive, manifest, and converter parsers are untrusted-input surfaces; kill trees and resource bounds need proof |
| Operational drift | Multiple UI trees, dirty working copy, external tool versions, and moving mirror state weaken reproducibility |
| Limited observability | Access logging is suppressed; job rows and stdout messages are the main evidence of failure |

These are prompts, not verdicts. [02-reviewer-brief.md](02-reviewer-brief.md) converts them into testable hypotheses and a scoring format.
