# 02 — Blind Reviewer Brief

## 1. Assignment

Review the Target System's technical structure using only this pack. Return a prioritised set of findings that would make the architecture safer, more correct, or easier to operate. You do not need to know what the records are about, who operates the system, or where it runs. Those facts are intentionally absent and are not decision inputs.

The review is **architecture-first**:

- Judge whether the described boundaries enforce their claimed properties.
- Identify failure modes created by the interaction of components, not isolated stylistic preferences.
- Distinguish a proven structural defect from a plausible hypothesis that needs source-level confirmation.
- Recommend the smallest coherent changes, including what should remain as-is.

Do not probe live hosts, search for omitted identifiers, or attempt to recover redacted information.

## 2. Operating assumptions supplied for review

Treat these as design intent, not proof:

1. One trusted operator controls the workstation and remote node.
2. LAN clients are personal devices, but the HTTP service itself has no user authentication.
3. The normal payload path should expose only the remote worker's network origin to peers and content hosts.
4. The system favours simple, recoverable operations over high availability.
5. A failed job may be retried manually; transparent resume is not a current requirement, though it is a candidate improvement.
6. SQLite and local filesystem semantics are acceptable at this scale; distributed storage is not assumed.
7. The remote worker is unprivileged, has no inbound control port, and is intended to be stateless between jobs.
8. Remote metadata lookup is explicit, may use credits, and is allowed to leave from the workstation.
9. Production runs from a working tree that may be ahead of version control; deployment provenance is therefore part of the review.
10. The browser UI is expected to work on phones and desktops over a private LAN without an app install.

If a finding depends on an assumption not listed here, state the assumption explicitly.

## 3. Evidence discipline

Use these tags in every material claim:

- **[F] Fact** — stated in the pack as an implementation observation with high confidence.
- **[I] Inference** — follows from combining two or more facts, but has not been demonstrated dynamically.
- **[H] Hypothesis** — plausible failure or strength requiring code inspection, a test, or runtime confirmation.

Confidence is separate from severity:

- **High confidence:** mechanism is explicit in the contracts or topology.
- **Medium confidence:** mechanism follows from the documented design but one branch is uncertain.
- **Low confidence:** depends on external libraries, deployment configuration, or unseen code.

## 4. Review lenses and scorecard

Score each lens from 1 to 5. A score of 5 means the structure is clear and the key failure paths are controlled or measured. A score of 1 means the structure cannot support the property without redesign.

| Lens | Question | Score | Confidence | Strongest evidence | Largest gap |
|---|---|---:|---|---|---|
| Boundary clarity | Are responsibilities and interfaces separable and explicit? | | | | |
| Data integrity | Are verification, atomicity, ordering and deduplication sound? | | | | |
| Concurrency correctness | Are shared state, races, leases and restart transitions controlled? | | | | |
| Security posture | Are trust boundaries, input validation, secrets and least privilege credible? | | | | |
| Failure recovery | What happens on timeout, disconnect, restart, disk pressure, partial import? | | | | |
| Operability | Can an operator observe, diagnose, roll back and reproduce state? | | | | |
| Change safety | Are build, deployment, schema and UI changes controlled? | | | | |
| Performance / capacity | Where are backpressure, fan-out and resource limits likely to bind? | | | | |
| Simplicity | Is complexity proportional to the problem, or duplicated across paths? | | | | |

Then give an **overall architectural verdict**: `sound with local fixes`, `sound but needs structural change`, or `not yet reviewable` (with the missing facts).

## 5. Finding format

Return findings in descending priority using this structure:

```text
ID: F-01
Title:
Severity: Critical | High | Medium | Low | Info
Lens:
Evidence tag: [F] | [I] | [H]
Confidence: High | Medium | Low
Preconditions:
Failure scenario: <event → state change → observable bad outcome>
Why the structure permits it:
Evidence in pack:
Cheapest useful test:
Recommended change: <minimum intervention; include alternative only if it changes the trade-off>
What to keep unchanged:
```

### Severity scale

| Severity | Meaning |
|---|---|
| Critical | Can cause broad compromise, destructive data loss, or uncontrolled external effect across a trust boundary |
| High | Can corrupt/release the wrong artifact, persistently consume resources, bypass a stated isolation claim, or leave a common failure unrecoverable |
| Medium | Causes incorrect state, confusing operations, avoidable downtime, or materially weaker defence in depth under realistic conditions |
| Low | Local robustness, maintainability, or edge-case defect with contained impact |
| Info | Material trade-off or wording issue that should be documented, not necessarily changed |

Do not inflate severity for hypothetical chains that require two independent compromised trusted components. Say what the trust assumption is.

## 6. Ranked hypotheses to test

These are the highest-value questions suggested by the topology. Add your own.

| ID | Hypothesis / question | Why the topology makes it plausible | Evidence that would confirm or kill it |
|---|---|---|---|
| RH-01 | Provider-controlled HTTPS URLs or redirects could reach loopback, private, link-local, or metadata-service addresses from the worker. | Fetch validation is described as syntactic; redirects re-enter validation; DNS resolution is not described as address-class checked. | Inspect URL validation and resolver path; test redirect and hostname resolving to non-public address; verify outbound firewall policy. |
| RH-02 | Any LAN-reachable client can queue work, enumerate recent jobs and ready file links, or fetch a file without being the browser that queued it. | No accounts; Host/Origin checks are browser-oriented; absent/blank client filter lists all recent jobs; read-by-ID/file do not check the client token; dedupe returns existing jobs across clients. | Route-by-route authorization matrix; call list with omitted/blank/bogus client; test cross-client dedupe and file fetch. |
| RH-03 | Plaintext HTTP exposes job titles, filenames, queue metadata, and delivered bytes to LAN observers. | HTTP-only LAN service, no TLS layer described. | Confirm bind scope and deployment network; identify whether any reverse proxy terminates TLS; review browser mixed-content implications. |
| RH-04 | A service restart can lose or falsely fail jobs that the UI or operator expects to continue. | Rows persist, but queue is in memory; startup marks all nonterminal rows failed; worker deletes temp data on channel loss. | Test kill/restart at each state; inspect UI copy and operator runbook; compare durable-queue claims. |
| RH-05 | Two service processes or overlapping operator actions can violate job dedupe, cleanup, or migration assumptions. | JobManager locking is process-local; SQLite allows multi-process access; no singleton listener guarantee on all platforms. | Launch second process or concurrent maintenance writer; inspect file locks and database uniqueness constraints. |
| RH-06 | Retention sweeps and active downloads can race, deleting a file being served or retaining one that should expire. | Leases are in-memory; expiry and delivery completion update rows separately; hard-link/copy publishing adds timing windows. | Stress cleaner versus Range/GET completion, clear-finished, restart, and clock jumps; inspect transaction boundaries. |
| RH-07 | Archive extraction or legacy conversion can be abused for resource exhaustion or unexpected parser behaviour. | Untrusted compressed content reaches Python ZIP code and an external complex converter; converter is not an OS sandbox. | Fuzz compressed member sizes and malformed containers; measure CPU/RSS/disk under caps; inspect process group kill and quotas. |
| RH-08 | Child processes can outlive a timed-out or disconnected job. | Several paths launch multiprocess tools; not every caller necessarily creates a new process group or kills descendants. | Inspect spawn flags and signal path for worker, transfer engine, converter; simulate parent death with active grandchildren. |
| RH-09 | The worker protocol can desynchronise or trust malformed lengths/events. | One raw JSON line plus raw bytes on one stream; no explicit version handshake; stdout reserved for payload while stderr carries both prefixed events and diagnostics. | Inspect limits and parser ordering; inject oversized/truncated headers, forged prefixes, binary stderr, early EOF, late stdout bytes. |
| RH-10 | An uncached-manifest or fallback path breaks the claimed all-payload-egress-through-worker property. | Metadata path normally leaves workstation; only cached manifests and worker transfer are explicit in the job path. | Enumerate every branch that opens public sockets; set egress policy allowing only worker and verify a cache-miss job. |
| RH-11 | All-local federation can return non-deterministic, mis-paginated, or duplicate results across adapters. | Round-robin merge is not global ranking; pagination over-fetches each source; dedupe depends on optional identifiers. | Build adapters with controlled interleavings and collisions; test deep offset, concurrent index publication, schema drift. |
| RH-12 | Candidate identifiers from remote metadata can be mistaken for verified download selectors. | Remote rows can carry noisy merged identifiers; only locally established mappings should create actions. | Inspect adapter action construction and enrichment; fuzz remote records with contradictory digests; ensure no direct queue bypass. |
| RH-13 | A stale reverse-index entry or manifest can select a different member than the bytes actually delivered. | Candidate extraction and selection use multiple paths; integrity depends on fingerprint check before indexing and re-check during transfer. | Test manifest replacement, duplicate digest with differing sizes, ambiguous filename matches, and shift in one-based index semantics. |
| RH-14 | Disk-space reserves are checked before acquisition but can be invalidated by growth or concurrent jobs. | Several independent checks and reservations exist across worker and workstation; two workers share free space. | Race multiple large jobs and retention; inspect check-versus-write window and global admission control. |
| RH-15 | The queue offers no fairness or backpressure, allowing one client or job type to starve others. | Fixed two-worker pool, unbounded FIFO, no per-client or per-mode quotas described. | Simulate slow peer job followed by many fast jobs; inspect queue growth, memory, API latency, and operator controls. |
| RH-16 | Import idempotence or publication can break if the process dies at an unlucky point. | Temp store plus hard-link publish is strong, but source files, tracking rows, and target names span separate operations. | Fault-inject between input download, validation, DB commit, hard link; inspect orphan and duplicate handling on rerun. |
| RH-17 | Operational drift makes the deployed system hard to reconstruct or roll back. | Dirty working tree; live, prototype, rollback and benchmark trees coexist; external tool versions are not pinned in one manifest. | Inventory deployment provenance, generated assets, environment overrides and manual copy steps; test clean rebuild reproducibility. |
| RH-18 | Failures are hard to diagnose because observability is thin. | Access logging suppressed; job errors and stdout messages dominate; cleaner and mirror backoff state are split. | Review log retention, correlation IDs, counters, alerting, and whether startup repair actions are auditable. |
| RH-19 | Remote lookup query construction or credential handling leaks data or permits injection into the upstream query language. | User terms are interpolated into a generated query after normalisation; bearer credential travels to one fixed HTTPS host. | Inspect every literal-building branch, length/family filters, escaping, error reflection, proxy environment, and key file permissions. |
| RH-20 | Hard-link publication or post-processing fallback can cross filesystem or TOCTOU boundaries. | Staging and final paths are under operator-configurable roots; conversion has a copy fallback; cleanup may remove sibling legacy outputs. | Test custom roots on different volumes, symlink swaps, concurrent cleanup, and collisions; inspect `O_NOFOLLOW`-equivalent protections. |

## 7. Questions the final review must answer

1. Which three issues would you fix before adding features, and why those three?
2. Which stated isolation or durability property is weakest, and what single test would falsify it?
3. Which complexity is essential and which is accidental duplication?
4. What can safely remain simple (for example, no accounts or no queue resume) if deployment assumptions are documented and enforced?
5. What must be measured before choosing a persistent-daemon transfer design with resume support over the current one-shot worker?
6. What evidence is missing, and what is the cheapest way to obtain it without exposing real data?

## 8. Deliverable back to the owner

Return, in this order:

1. Overall verdict and scorecard.
2. Top findings, maximum ten, ordered by severity and confidence.
3. Three hypotheses you rejected and why.
4. Recommended target-state changes, grouped as `now`, `next`, `later`.
5. A minimal verification plan for each `now` change.
6. Residual risks and explicit assumptions.
7. Anything in the handover that was ambiguous or internally inconsistent.

A concise, falsifiable review is more useful than a long catalogue of generic best practices.
