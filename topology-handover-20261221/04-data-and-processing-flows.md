# 04 — Data, Search, and Processing Flows

This file traces how state moves between stores and components. Names are aliases; no real schema identifiers are reproduced.

## 1. Logical store map

```mermaid
flowchart LR
  subgraph READ["Serving read path"]
    D1[("S-D1 primary sharded index")]
    D2[("S-D2 baseline index")]
    D3[("S-D3 secondary index")]
    D4[("S-D4 tertiary index")]
    D5[("S-D5 compact index")]
    D7[("S-D7 optional local index")]
    X1[("S-X1 reverse mapping")]
    X3[("S-X3 identifier lookups")]
  end

  subgraph OPER["Operational path"]
    J1[("S-J1 job state")]
    F1[("S-F1 media root")]
  end

  subgraph AUX["Out-of-band sources"]
    CACHE[("S-X2 manifest cache")]
    RAW[("S-O1 raw imports and spools")]
    INVENTORY[("S-X3 release inventory")]
  end

  D1 --> SEARCH["Federated search"]
  D2 --> SEARCH
  D3 --> SEARCH
  D4 --> SEARCH
  D5 --> SEARCH
  D7 --> SEARCH
  SEARCH --> HYDRATE["Hydration"]
  X1 --> HYDRATE
  X3 --> HYDRATE
  HYDRATE --> QUEUE["JobManager"]
  INVENTORY --> QUEUE
  CACHE --> QUEUE
  QUEUE --> J1
  QUEUE --> F1
  RAW --> D1
  RAW --> D2
  RAW --> D3
  RAW --> D4
  RAW --> D5
  RAW --> X1
```

## 2. Store ownership and access discipline

| Store alias | Unit of consistency | Access mode during service | Maintenance writer | Important coupling |
|---|---|---|---|---|
| S-D1 | One base DB plus many immutable shard DBs | Read-only, sequential per shard | Shard importer publishes a whole file | Search loops across shard files; there is no single global snapshot cursor |
| S-D2 | One baseline SQLite/FTS file | Read-only, immutable URI | Baseline builder | Provider-specific joins used by federated hydration |
| S-D3 | One relational/FTS SQLite file | Read-only | Bulk table importer | Source IDs and release mapping join through mapping layer |
| S-D4 | One relational/FTS SQLite file | Read-only | Bulk table importer | Candidate hashes may be unverified; selector must re-check |
| S-D5 | One compact lookup SQLite file | Read-only | Snapshot builder/importer | Records may join the mapping store by digest |
| S-D7 | One optional local SQLite store | Read-only | Local mirror builder | Exists only when explicitly built; local files served by fixed route |
| S-X1 | SQLite mapping DB in WAL mode | Read-only for lookups; writer used by maintenance | Mirror / archive-map importer | Manifest rows and member rows can be ahead of cached files and vice versa; mirror intersects both |
| S-X2 | One manifest file per release fingerprint | Read for select; fetched cache-miss on metadata path | Mirror / on-demand fetch | File existence alone is not treated as proof; parser checks fingerprint |
| S-X3 | Lookup and membership stores plus inventory JSON | Read-only | Snapshot builders / pinned fetch | Reports and lookups may refer to rows absent from local file mappings |
| S-J1 | Single SQLite job DB, WAL | Read/write | In-process JobManager and cleaner | Process-local locking; startup mutates active rows to failed |
| S-F1 | Filesystem hierarchy | Staged writes, hard-link publication, reads, deletes | Retrieval, conversion, cleaner | Path containment and lease semantics are filesystem-level, not DB-transactional |
| S-O1 | Raw downloads, extracted shard inputs, bundle archives | Maintenance only | Operators and importers | Can consume large disk; locks and free-space floors are the only coordination |

## 3. Ingestion and maintenance pipelines

### 3.1 Baseline build

```mermaid
flowchart LR
  A["Pinned remote tabular shards"] --> B["HTTPS fetch"]
  B --> C["Hash verification"]
  C --> D["DuckDB read / transform"]
  D --> E["SQLite + FTS build"]
  E --> F["Integrity check"]
  F --> G[("S-D2 baseline index")]
```

- Inputs are pinned by source location and digest in the builder's data source file.
- File downloads are parallel and hash-checked before DuckDB import.
- The baseline merges one open text catalog and one structured snapshot during build.
- Existing output handling is operationally simple rather than online-migrated; the guide advises building updates in a fresh directory.

**Structural risk:** the guide, source pins, and running store can drift independently. The builder is not a daemon and does not advertise schema version to the serving process.

### 3.2 Secondary and tertiary bulk imports

- One importer reads compressed relational exports, normalises records, builds a fresh SQLite/FTS store in a temporary directory, checks FTS integrity, and publishes by hard link.
- Another compact identifier mapper scans large compressed membership lists and records exact identifier membership. It builds against a temporary location and renames into place.
- A third pipeline hashes identifiers into compact fingerprints and keeps a separate candidate lookup keyed by those fingerprints; reported candidate hashes are explicitly not trusted until matched to downloaded bytes.
- Legacy mapping scripts read selected table exports and join them to the mapping store only under exact identity and collection context.

**Structural risk:** each store has its own snapshot time. There is no global epoch embedded in result rows, so a page can combine records from different maintenance states.

### 3.3 Sharded primary import

```mermaid
sequenceDiagram
  participant OP as Operator
  participant SYNC as Sync coordinator
  participant TR as Transfer engine
  participant VER as Gzip/size verifier
  participant IMP as Shard importer
  participant PUB as Immutable store set

  OP->>SYNC: run sequence or limited batch
  SYNC->>SYNC: acquire non-blocking OS file lock
  SYNC->>SYNC: load pinned manifest + check imported hashes
  loop alternating families, bounded by limit
    SYNC->>TR: fetch one selected member into private folder
    TR-->>SYNC: file paths
    SYNC->>VER: check size and read every gzip member to EOF
    VER-->>SYNC: pass/fail
    SYNC->>SYNC: check disk reserve
    SYNC->>IMP: submit import while next fetch may start
    IMP->>IMP: hash input; skip if SHA-256 already recorded
    IMP->>IMP: build SQLite/FTS in temp dir
    IMP->>IMP: FTS integrity check + commit
    IMP->>PUB: hard-link temp store to final shard name
  end
  SYNC->>PUB: verify all submitted imports completed
```

Detailed semantics:

- A non-blocking file lock prevents two coordinators on the same control file; unsupported/contended locks fail early.
- Each shard has its own subdirectory so transfer control files cannot corrupt a neighbouring shard.
- Size is checked against the pinned listing; gzip is fully read, not merely sampled.
- Import hashing gives idempotence: rerunning a shard whose SHA-256 is already recorded yields zero new rows.
- Each shard becomes a separate immutable DB rather than appending into a hot store, so queries do not block on import writes.
- Import uses reduced durability settings inside the temp build, then closes and publishes through a hard link. FTS integrity is checked before publish.
- Disk floors apply before transfer, before build, and optionally while another import is in flight.

**Review targets:** lock file lifetime, orphaned temp builds, duplicate destination creation between two hosts/processes, free-space check races, FTS consistency after unusual input termination, and semantics when a shard contains only already-seen records.

### 3.4 Manifest mirror

```mermaid
flowchart TD
  A["Load pinned release inventory"] --> B["Validate distinct fingerprints and shape"]
  B --> C["Acquire mirror lock + open mapping DB"]
  C --> D["Adopt existing valid local manifests via hard links"]
  D --> E["Build priority heap<br/>cached first, active before obsolete,<br/>round-robin by collection"]
  E --> F{"active < 2 workers?"}
  F -->|yes| G["Fetch missing manifest from replay source"]
  G --> H["Verify fingerprint + parse member order"]
  H -->|success| I["Transaction: insert release/member rows"]
  I --> J["Delete item backoff; update coverage"]
  H -->|failure| K["Classify 404/410 vs rate-limit vs transient"]
  K --> L["Persist item or global backoff"]
  F -->|no| M["Wait for first completion"]
  J --> F
  L --> F
```

- Inventory validation rejects duplicate fingerprints and malformed fingerprint lengths.
- Cached manifests are linked into a canonical fingerprint-named cache only after the parser confirms their fingerprint matches.
- A DB row may remain after a cached manifest disappears; progress is the intersection of inventory, mapping rows, and valid cache files.
- Two workers fetch at most every four seconds when starting a network-backed item; cached items do not consume that start slot.
- 403/429/503, `Retry-After`, or three consecutive failures trigger global cooldown with capped exponential growth. Missing items (404/410) are deferred longer and not retried in the same pass.
- Up to two retries occur for transient failures; a minimum 24 GiB free-space floor pauses the run.
- The loop persists per-item and global backoff timestamps, so restart resumes rather than restarts.

**Review targets:** fairness across groups, stale cache intersection semantics, abrupt kills between file write and DB insertion, long-run drift in pinned inventory, and backoff reset conditions.

### 3.5 Optional archive-bundle import

- A streamed tar archive is parsed with a separate archive-parser interpreter, not the production runtime.
- The importer validates the bundle's published SHA-256 while streaming.
- It accepts only regular members whose manifest fingerprint is present in the pinned inventory; archive paths and bundled scripts are ignored.
- Verified manifests are copied/linked into canonical cache names.
- Mapping publication uses the same transaction path as the mirror and reports a reusable mapping count.

**Structural risk:** this is a second parser and import route for the same cache. Behavioural divergence from the HTTP mirror route is possible.

### 3.6 Identity-to-release mapping

- Mapping attempts combine source identity, collection context, and content digest.
- Records with overlapping names are disambiguated by collection plus release fingerprint.
- A reported digest candidate alone is insufficient; the contract records why multiple mappings were rejected.
- These scripts write to S-X1/S-D1 or support D4 joins; they are not transactional with the source index import.

## 4. Search and hydration flow

```mermaid
sequenceDiagram
  participant UI as Browser UI
  participant API as HTTP edge
  participant FED as Federation
  participant ADP as Local adapters
  participant MAP as Mapping/lookup stores
  participant REM as Remote gateway

  UI->>API: search(source, terms, page)
  alt D0 aggregate local
    API->>FED: local query
    FED->>ADP: run installed adapters, max 4 concurrent
    ADP-->>FED: ordered per-adapter rows
    FED->>FED: interleave + dedupe + slice
  else D1..D7 single local
    API->>FED: local query
    FED->>ADP: one adapter with offset/limit
    ADP-->>FED: page
  else D6 remote
    API->>REM: explicit query, 1-3 families
    REM-->>API: merged rows, max 60
  end
  API->>FED: hydrate result rows
  FED->>MAP: exact digest membership + release candidates
  MAP-->>FED: mapping metadata, optional local path
  API-->>UI: raw page + mapping info
  UI->>UI: normalise to UI record shape, render actions
```

### Search consistency notes

1. D0 ignores per-source offsets and receives `limit + offset` from each local adapter. The merged iterator then slices to the requested window.
2. The merge loop interleaves one result from each adapter in order, not by score. Per-adapter relevance order matters only within each lane.
3. Dedupe identity is first available digest, otherwise record ID, otherwise source ID. Records from different editions sharing a digest collapse to one card; records lacking both strong identifiers may not collapse.
4. Identifier-shaped D0 queries may query the primary exact-ID path and also add legacy fingerprint or membership rows. Deduplication prefers existing primary rows.
5. Single-source D1–D7 calls forward offset and limit directly, so adapter-specific query cost and correctness differ from D0.
6. Hydration never turns remote candidate hashes into selectors by itself: it requires a mapping candidate whose digest matches and an exact action capability.
7. Search errors from local SQLite or invalid pagination become generic page failures; remote lookup failures are isolated and do not switch the selected source automatically.

**Review targets:** whether users can miss records at page boundaries, whether repeated pages are deterministic while an importer publishes a new shard, whether adapter timeouts are uniform, and whether dedupe merges distinct records that merely share content identity.

## 5. Direct mapped-file job sequence

```mermaid
sequenceDiagram
  actor U as LAN client
  participant API as HTTP/Job API
  participant JM as JobManager
  participant DB as Job store
  participant RS as Resolver
  participant ST as Media staging
  participant TC as Tunnel client
  participant WK as Remote worker
  participant TE as Transfer engine
  participant PN as Peers

  U->>API: POST queue(mode=file, digest, exact source)
  API->>JM: submit
  JM->>DB: dedupe check + insert queued
  JM-->>API: 202 job
  JM->>DB: resolving
  JM->>RS: resolve exact mapping
  RS->>RS: verify manifest fingerprint + select one member
  alt target already present
    RS-->>JM: existing valid path
  else needs transfer
    JM->>TC: stdin JSON + manifest
    TC->>WK: SSH stdin/stdout/stderr
    WK->>TE: spawn selected-member transfer
    TE->>PN: obtain missing pieces
    loop every ~0.25 s
      WK-->>TC: stderr progress(done)
      TC-->>JM: progress
      JM->>DB: throttled progress/speed/ETA
    end
    WK-->>TC: stderr complete(size)
    WK->>TC: stdout payload bytes
    TC->>ST: write staging file
    TC-->>JM: validate declared size
  end
  JM->>JM: verify size + digest, mode 0600
  JM->>ST: hard-link to final deterministic path
  JM->>DB: ready + expiry
  WK->>WK: remove temp dir
  loop while active / idle
    U->>API: GET jobs(client)
    API-->>U: public job rows
  end
  U->>API: GET job file (optional Range)
  API->>JM: acquire serving lease
  API->>U: bytes
  API->>JM: release(completed)
  JM->>DB: extend expiry if complete
```

### Branch details

- If destination already exists as a regular non-symlink file and passes later verification, the resolver reuses it and marks ready with `reused=true`.
- A content-identity mismatch at the local final check fails the job and leaves no published deliverable from that attempt.
- If the remote channel dies, the local watchdog fires at the outer timeout or stdout closes; JobManager marks the job failed in the generic exception path.
- Manifest cache lookup occurs **before** the tunnel call. If the manifest is uncached, that lookup uses the metadata path on the workstation.

## 6. Alternate extraction job sequence

```mermaid
sequenceDiagram
  actor U as LAN client
  participant JM as JobManager
  participant IDX as Identifier lookup + mapping
  participant TC as Tunnel client
  participant WK as Remote worker
  participant ST as Local private staging
  participant EX as Archive scanner/extractor
  participant OUT as Media root

  U->>JM: queue(mode=alternate, identifier, digest)
  JM->>IDX: require exactly one matching row
  JM->>IDX: locate containing release + archive member
  JM->>TC: send manifest + archive index
  TC->>WK: SSH request
  WK-->>TC: progress(archive bytes)
  WK->>TC: stream complete archive
  TC->>ST: write archive
  Note over JM,ST: archive registered as intermediate before transfer
  JM->>EX: scan members without using names as paths
  EX->>EX: find digest-matched member
  EX->>OUT: stream member to fixed private path; verify digest; hard-link
  JM->>JM: remove archive/staging
  JM->>JM: verify delivered member exists and path is contained
  JM-->>U: ready; only final member file is exposed
```

### Ordering guarantees

- The archive must exist before extraction; no member is published directly by the worker.
- Only after digest verification is the member hard-linked to its final content-derived name.
- The source archive is removed before ready and before any file URL becomes available.
- On failure or process restart, the registered intermediate and stale staging directories are removed.
- Cleanup records intermediate byte count and cleaned timestamp for the API/UI.

**Review targets:** whether a digest collision could select the wrong member, whether all ZIP error classes are caught, whether compressed size is bounded independently of expected member size, and whether cleanup is guaranteed if the process is killed hard between publication and ready update.

## 7. Direct open-file job sequence

```mermaid
sequenceDiagram
  actor U as LAN client
  participant JM as JobManager
  participant OP as Open resolver
  participant TC as Tunnel client
  participant WK as Remote worker
  participant GW as Remote metadata gateway
  participant HOST as Candidate content host
  participant ST as Local staging

  U->>JM: queue(mode=open, identifier)
  JM->>OP: normalise identifier; deterministic target path
  OP->>TC: fetch metadata HTTPS URL
  TC->>WK: SSH request(mode=https)
  WK->>GW: curl with deadline/max size
  GW-->>WK: metadata + candidate URLs
  WK-->>TC: stdout metadata; status/redirect event
  OP->>OP: require echoed identifier; collect up to 4 candidates
  loop candidates
    OP->>TC: fetch payload URL
    TC->>WK: SSH request(mode=https)
    WK->>HOST: curl (follow redirects by re-issued validated request)
    HOST-->>WK: bytes / redirect
    WK-->>TC: stdout bytes + status
    TC->>ST: write candidate
    OP->>OP: size cap, magic/trailer, optional external validation
    alt valid
      OP->>OP: mode 0600 + hard-link to target
      OP-->>JM: path
    else invalid
      OP->>OP: delete candidate, try next
    end
  end
  JM->>JM: optional compatibility conversion; ready
```

### Egress nuance

- With the tunnel enabled, both the metadata lookup and candidate payload fetch go through the remote worker, one SSH invocation per HTTP resource. Redirects within a resource are handled by returning the 3xx status to the local caller and opening another worker request for the next URL.
- With tunnel disabled, the same logic uses local curl. This mode is intended for testing but remains reachable through configuration.
- The quick validation checks container structure, not semantic safety. The optional external validator is invoked when installed.

## 8. Compatibility conversion flow

1. After base verification, inspect the artifact name for legacy wrapper types.
2. If conversion is not required, return the verified file unchanged.
3. If required, emit `converting`; create a private temporary directory beside the source; create an empty config directory inside it.
4. Spawn the external converter as a direct argv list with bounded title/creator arguments; stdout/stderr go to a private log; stdin is null.
5. Poll process at 0.25 s; on timeout or exception terminate, wait 5 s, kill; always clean temp directory.
6. Validate candidate archive members, manifest markers, package declaration, and presence of non-trivial content.
7. Try hard-link to the deterministic derived filename; if destination already exists, validate and reuse it.
8. If hard-linking fails, copy metadata/bytes to destination and validate again. Emit `finalizing`, return derived path.
9. JobManager marks ready; both source and derived path are tracked. Cleanup removes both when the job expires or is cleared, including older sibling legacy files.

**Review targets:** the copy fallback's atomicity, concurrent conversions of the same source, whether validation is strong enough to reject malformed packages, converter configuration isolation, and cleanup of old siblings with similar stems.

## 9. Retention, clear, and startup sweeps

| Trigger | Action | Lease-aware | Persisted effect |
|---|---|---|---|
| Normal success | Ready + expiry = now + retention | n/a | Yes |
| Full file delivery completes | Reset last-delivered + expiry | Yes | Yes |
| HTTP Range partial / abort | Release lease without resetting clock | Yes | No expiry extension |
| Background cleaner due | Remove expired file + mark row expired | Yes, skips in-use paths | Yes |
| Clear finished for client | Delete finished rows and unreferenced ready files; leave active work | Checks references and in-use | Yes |
| Restart startup | Fail nonterminal rows, sweep stale staging, normalize legacy/invalid outputs | No active leases survive process death | Yes |
| Clear with retention `0` | Manual clear still removes finished files; automatic expiry disabled | Yes | Row updates remain |
| Alternate immediate cleanup | Remove source archive before ready and on every failure | n/a | Intermediate cleaned timestamp |

## 10. Cross-path failure matrix

| Failure | Search path | Queue path | Worker path | Cleanup path |
|---|---|---|---|---|
| Local store missing | Optional D7 omitted; required selected store errors | Mapping may fail with no unique mapping | Not reached | n/a |
| SQLite lock/busy | Query may fail or wait according to adapter timeout | Up to 30 s connect / 15 s busy | Not reached | Cleaner may contend with workers |
| Remote gateway unavailable | D6 shows remote-specific failure; local source unchanged | Open-mode resolve fails; job failed | No child or HTTP failure event | Ready not reached; temp removed |
| Unreachable peer network | n/a | Timeouts; long budget for large peer jobs | Child exceeds deadline or stays no-peer; termination path | Worker and local staging cleaned |
| Tunnel authentication/host-key failure | n/a | SSH fails before worker starts; job failed | No remote temp created | Local pipes closed by `finally` |
| Manifest mismatch/fingerprint | Hydration may omit mapping | Selector raises before transfer | Not reached | No payload published |
| Digest/size mismatch | Search may still display candidate row | Final verification fails; job failed | Payload may have been streamed | Staging removed; existing final untouched |
| Remote disconnect mid-transfer | n/a | Watchdog/EOF marks failed | Child terminated; temp dir removed | Local partial staging removed |
| Process crash mid-job | In-flight search dies | In-memory queue lost | Remote worker sees closed channel; removes temp | Startup marks job failed and sweeps staging |
| Disk low | Searches may fail to write temp FTS? | Free-space checks reject before transfer/build | Worker rejects below 512 MiB | Mirror pauses below 24 GiB |
| Expired file still cached by client | n/a | Fresh request creates new job if needed | Re-download path | Old URL returns 410 |

## 11. Flow-level review conclusions to validate

- The **integrity chain** is strongest where it is content-addressed end to end: mapping fingerprint → single member → receive size → local digest → atomic link → optional structural validation.
- The **weakest consistency edges** are between stores maintained at different times and between DB state and filesystem state on abrupt process death.
- The **largest isolation ambiguity** is not the stateless worker itself, but which branches may still open public sockets from the workstation.
- Persistent resume is a data-retention feature spanning worker storage, local job state, and abandonment policy; it cannot be added by swapping only the transport binary.
