# Requirements

Status: proposed. MUST denotes a required acceptance criterion when its milestone is reached, not current implementation.

| ID | Requirement | Gate |
| --- | --- | --- |
| R01 | Core MUST use provider and tool interfaces, never hard-code service or model semantics. | M1/M6 |
| R02 | Discover MCP tools using official SDK; namespace by server, snapshot schemas and reject ambiguous names. | M1 |
| R03 | Validate model proposals and final effective arguments against appropriate schemas; reject unsupported/malformed inputs without dispatch. | M2 |
| R04 | Default-deny grants; explicit allowed servers/tools; approval for public writes/mutations/unknown effects; destructive actions denied unless explicitly authorized by policy and operator. | M2 |
| R05 | Bind approval to immutable effective action, config/schema versions and secret references; reauthorize on changes. | M2 |
| R06 | Enforce deadlines, action/error/token budgets, cancellation and rate limits; stop safely when reached. | M2 |
| R07 | Store secrets outside prompts/logs; inject only scoped values; redact inbound/outbound diagnostics and reject model-supplied managed arguments. | M3 |
| R08 | Verified state and event ledger record attempts, approvals, dispatches and classified outcomes; no success from narration or skipped calls. | M3/M4 |
| R09 | Uncertain effects remain UNKNOWN; reconcile by read-only domain evidence or operator review; never blind-retry mutations. | M3/M4 |
| R10 | Bound context by provider limits, preserve tool call/result pairing, state, errors and provenance; stop if required context cannot fit. | M4 |
| R11 | Replay sanitized fixtures without live network or secrets; deterministic state reductions and audit reports. | M4 |
| R12 | Divebots integration handles private seat/stool keys, prerequisites, response errors and verified departure, through configuration or isolated integration hooks. M5 also requires verified qualified local inference on BLOCBIRD through a provider satisfying R06/R10 and the same ledger executor, configurable provider and model selection, trusted request-specific accounting and controlled ledger-enabled synthetic MCP execution before the reference service. No mandatory cloud inference. | M5 |
| R13 | Integrate unrelated MCP service using configuration or extension without changing core. | M6 |
| R14 | Persistent memory isolated by agent, opt-in, provenance and retention; memory never grants authority. | M7 |
| R15 | Rootless isolated execution, least privilege, scoped egress and no host secrets; document residual risk. | M8 |
| R16 | Concurrent agents have isolated state, credentials, quotas and cancellation. | M9 |
| R17 | Scheduled/event-driven execution has explicit grants, overlap protection, bounded runs and stop mechanism. | M10 |
| R18 | Additional provider passes same contract suite; provider-specific settings isolated. | M11 |
| R19 | Compare agents using repeatable fixtures and verified outcomes, recording model tag/digest, parameters, hardware, prompt, schema and versions. | M12 |
| R20 | English docs, reproducible locked dependencies, testable recovery, sanitized evidence and maintainer approval. | All |

## Nonfunctional requirements
Local-first; no mandatory cloud account. Explicit authorization for remote data transmission. Fail closed on missing permissions, invalid config, unknown schema semantics or unavailable required secrets. Use UTC timestamps, stable IDs and versioned schemas. Cap response sizes and retention; preserve Unicode. No arbitrary code in declarative rules. Avoid mandatory GPU assumptions in tests. Performance budgets are measured before numerical targets are set; no unverified throughput or security claims.

## Scope
A tool being discoverable does not imply approval to use it. Basic generic support is limited to compatible server capabilities and transports; unsupported MCP features must be reported, not silently emulated. No unrestricted host execution, automatic server installation, training, GUI or distributed execution in initial releases.

Maintainer decision 2026-12-16: [ADR 0008](../decisions/0008-qualified-local-inference.md) supersedes the provider-specific M5 Ollama gate. R06/R10 and all other security requirements are unchanged. No provider qualifies by name, isolation alone or mock evidence.

Maintainer-approved [ADR 0010](../decisions/0010-inference-admission-deadline.md) defines R06 inference deadline enforcement as atomic on-time admission, bounded cancellation/cleanup and rejection of late results. No expired queued admission; valid admitted isolated compute may start late due to scheduling. R10 exact accounting and all tool authorization/dispatch deadlines remain unchanged. No qualified provider yet.
