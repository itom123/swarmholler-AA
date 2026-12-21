# 06 — Evidence Register

This register tells the blind reviewer how each major class of claim was established without exposing source identifiers. “Static inspection” means the implementation was read before sanitisation; no source excerpts or identifying filenames are shipped.

| ID | Claim class | Evidence type | Confidence | Limitation |
|---|---|---|---|---|
| E-01 | Workstation hosts a threaded HTTP service, static page, search federation, job manager, cleaner and local post-processing | Static inspection of runtime entry points and handler/manager code | High | Running binary was not attached to or stepped through |
| E-02 | Queue concurrency defaults to two workers; cleaner runs periodically | Static inspection of constructor defaults and thread starts | High | Effective values can be overridden by launcher/environment |
| E-03 | Search federation fans out to up to four adapters and merges by interleave plus identity dedupe | Static inspection of federation layer | High | Real per-adapter performance and all schema branches were not executed |
| E-04 | D6 remote lookup is explicit, separate from local sources, and uses a bearer credential | Static inspection of remote adapter, UI adapter and copy | High | Upstream account entitlement and live availability are outside the pack |
| E-05 | Production payload path normally uses one SSH child per job with stdin/stderr/stdout protocol | Static inspection of tunnel client, one-shot worker, retrieval and UI documentation | High | No live traffic capture |
| E-06 | Uncached manifest lookup and remote search/maintenance use workstation egress | Static inspection of resolver path, manifest client, remote adapter and documentation | High | Effective deployment firewall could alter observed origins but not code path |
| E-07 | Worker has no control port and cleans its private temp directory on normal error/timeout/channel paths | Static inspection of worker process lifecycle | High | Hard machine crash relies on next-start stale sweep |
| E-08 | Content-digest jobs verify expected size and digest before hard-link publication | Static inspection of retrieval, extraction, open-file and publishing helpers | High | Some direct HTTPS artifacts lack a catalog digest and use structural checks instead |
| E-09 | Manifest parsing requires exact fingerprint and one selected member; ambiguous selections fail | Static inspection of manifest verifier and selector branches | High | Dependency parser output was not fuzzed here |
| E-10 | Archive member paths are ignored; fixed private output path is used | Static inspection of archive extraction helper | High | No adversarial archive corpus was run |
| E-11 | Job state persists in SQLite WAL, but in-flight rows are failed on startup and queue is in-memory | Static inspection of job store initialisation and worker queue | High | A second deployment mode could add recovery outside inspected code; none is described |
| E-12 | Retention defaults to 24 h; active responses hold in-memory leases; completed delivery resets expiry | Static inspection of JobManager, file-serving handler and UI adapter | High | Timing under real concurrent load was not measured |
| E-13 | Host allowlist and same-origin checks exist; there are no user accounts or TLS; job list is unfiltered when client is omitted/blank, and read-by-ID/file do not check client | Static inspection of HTTP handler, job manager and launcher documentation | High | A reverse proxy could add TLS/auth outside this tree; pack assumes direct service |
| E-14 | HTTPS fetch validation is syntactic, not resolved-address-class validation | Static inspection of local and worker URL checks and tunnel client | High | DNS/firewall controls may reduce exploitability; not verified |
| E-15 | Maintenance processes mirror/index/build independently of HTTP runtime | Static inspection of maintenance modules and process table | High | Long-running mirror state changes continuously; only a point-in-time observation |
| E-16 | Live UI is built separately from a synthetic prototype, with a small live adapter and rollback page | Static inspection of UI source trees, build docs and root asset | High | Browser visual/runtime QA not re-run for this pack |
| E-17 | Working tree was dirty at snapshot | Repository status inspection after referenced session closed | High | No claim that production deployment exactly matches working tree |
| E-18 | Service listener was bound to loopback at snapshot | Local socket/process observation after session closed | High | Not a statement about the launcher default or prior LAN exposure |
| E-19 | Mirror still running at snapshot | Local process table and advancing maintenance log | High | Not a guarantee it remained healthy after snapshot |
| E-20 | Persistent-daemon transport trial passed protocol and exact-byte checks but did not displace one-shot worker | Completed session final report plus raw benchmark result structure and process cleanup transcript | Medium-high | Single synthetic loopback environment, short durations, small fixtures; no real public-network trial; remote state reported, not independently re-probed |
| E-21 | Candidate trial used more memory under concurrency and exhibited stronger resume than incumbent | Trial report summary and raw result fields | Medium | Small instance, two-job sample; not statistical proof |
| E-22 | Unit/HTTP/loopback test coverage exists across modules | Static inventory of test suite and test helpers | Medium-high | Tests were not all rerun for this handover; coverage quality not independently scored |
| E-23 | No load, soak, adversarial parser, or full fault-injection results are present | Absence in supplied docs/reports and inspected file set | Medium | Internal unrecorded tests may exist; absence is evidence only for this pack |

## Interpretation rules

- **High-confidence structural facts** are suitable for reasoning without further confirmation.
- **Exploitability or race presence** always requires a hypothesis marker until a concrete code path or test is supplied.
- **Operational state** is a snapshot, not a standing guarantee.
- **Benchmark conclusions** apply to controlled loopback fixtures unless explicitly stated otherwise.
- Missing evidence is not proof of absence of a control; it means the reviewer should not award credit for it.
