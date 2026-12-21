# Target System — Blind Technical Topology Handover

**Snapshot:** 2026-12-21, after the referenced evaluation session closed at **04:22:59 UTC**.  
**Purpose of this pack:** let a reviewer who has no prior context evaluate the technical structure and return prioritised, evidence-linked findings.  
**System label:** `Target System` (neutral alias). No real product, source, store, host, path, or record identifiers are included.

## Read this first

The Target System is a local-first service on one operator workstation with a companion one-shot worker on a remote Linux node. A browser UI talks to a local HTTP service; that service searches local index stores, optionally calls a remote metadata gateway, and queues file-delivery jobs. Job payload egress normally uses dedicated SSH worker invocations: one per peer-assisted job, or one per HTTPS resource/redirect within a direct-file job. Data acquisition and index maintenance run as out-of-band tools on the workstation. A single-page UI is built from a separate source tree and copied into the service's static entry point.

The architectural centre of gravity is the split between:

1. **read-only local search and hydration**,
2. **an explicitly triggered remote metadata plane**, and
3. **a per-job payload plane** whose public-network traffic is intended to originate from the remote worker.

A reviewer should test whether the implementation actually preserves those separations and the stated invariants under concurrency, restart, hostile inputs, and operational drift.

## Redaction contract

This pack was written for blind structural review. Removed or abstracted: project and organisation names; source/provider/collection names; database, table, schema, column, file and process names; real record metadata; counts, sizes, dates, identifiers and checksums derived from data; hostnames; IP addresses; ports; paths; URLs; credentials; cookies; logs; exports; screenshots; production source excerpts. Numeric values retained below are implementation controls or protocol constraints, not observed dataset values. Symbolic placeholders such as `$WORKER_ALIAS`, `$MEDIA_ROOT`, and `$STATE_STORE` are deliberate.

If a statement requires a forbidden identifier, it is phrased as a role, an alias, or an invariant. Do not infer that an omitted name means the component is absent.

## Snapshot status

| Item | State at snapshot |
|---|---|
| Referenced evaluation session | Closed; all listed tasks completed |
| Local service | Running and listening on a loopback interface |
| Long-running maintenance job | Manifest-mirror process still running out-of-band; its state was not frozen for this pack |
| Candidate persistent-daemon transport | Benchmarked only; not wired into the service; remote trial software and data removed; experiment files retained locally; current one-shot worker unchanged |
| Repository state | Working tree contains modified tracked files and untracked runtime/build/report trees; deployment is not proven to match any commit |
| Unrelated workspace material | An untracked Android WebView browser reference tree exists beside the runtime but is not imported or wired into it |
| Evidence basis | Source inspection, local process/listener observation, session result summary, and the candidate-trial report |

The external node and its cleanup were reported by the completed session; this pack did not perform a new remote probe.

## Pack contents

| File | Use |
|---|---|
| [01-system-topology.md](01-system-topology.md) | Main as-built topology: context, containers, responsibilities, trust boundaries, invariants, current state |
| [02-reviewer-brief.md](02-reviewer-brief.md) | Blind-review instructions, severity scale, scoring lenses, ranked hypotheses, finding template |
| [03-interface-contracts.md](03-interface-contracts.md) | Normalised HTTP surface, job state machine, worker wire protocol, validation and file-publishing contracts |
| [04-data-and-processing-flows.md](04-data-and-processing-flows.md) | Logical store map, ingestion/index pipelines, search and retrieval sequences, cleanup and restart paths |
| [05-operations-and-assurance.md](05-operations-and-assurance.md) | Runtime/process model, configuration knobs, controls, reliability properties, observability, test evidence, trial outcome |
| [06-evidence-register.md](06-evidence-register.md) | What is directly observed, inferred, reported by the session, or left uncertain |
| [topology.json](topology.json) | Machine-readable graph of nodes, stores, interfaces, boundaries, invariants, state and review hypotheses |
| [diagrams/context.mmd](diagrams/context.mmd) | Renderable Mermaid context diagram |
| [diagrams/containers.mmd](diagrams/containers.mmd) | Renderable Mermaid container/component diagram |
| [diagrams/job-sequence.mmd](diagrams/job-sequence.mmd) | Renderable Mermaid payload-job sequence |
| [diagrams/ingestion.mmd](diagrams/ingestion.mmd) | Renderable Mermaid ingestion and maintenance dataflow |
| [SHA256SUMS.txt](SHA256SUMS.txt) | Integrity manifest for the pack contents |

## Suggested review sequence

1. Read sections 1–4 of [01-system-topology.md](01-system-topology.md) for the structural model.
2. Check [03-interface-contracts.md](03-interface-contracts.md) for boundary semantics before judging reliability or security.
3. Use [04-data-and-processing-flows.md](04-data-and-processing-flows.md) to trace consistency and failure paths.
4. Work through [02-reviewer-brief.md](02-reviewer-brief.md); return ranked findings rather than a narrative summary.
5. Mark every claim as **Fact**, **Inference**, or **Hypothesis**. The pack intentionally gives no production code, so some hypotheses need a code-level follow-up.

## Ground rules for the reviewer

- Evaluate structure, not the real-world identity or subject matter of the records.
- Do not probe live systems, search for the omitted names, or request raw data.
- Treat benchmark results as scoped evidence, not proof of superiority over the real public peer population.
- Separate correctness defects from design trade-offs and from missing evidence.
- Prefer concrete failure scenarios with preconditions and observable effects over generic advice.
- A useful final answer names the fewest changes that remove the most risk, and states what should not change.
