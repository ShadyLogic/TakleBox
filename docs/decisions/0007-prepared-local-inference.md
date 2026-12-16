# ADR 0007: Prepared local inference design review

Status: DESIGN REVIEW AUTHORIZED via PR #66 (candidate CI 49717284738 and integrated CI 49722458900 PASS both jobs, zero differences). M5.2a investigation complete, trusted accounting and live execution BLOCKED. The paper/source design and security review is COMPLETE per maintainer-supplied report dated 2026-12-16. The historical proposal below is retained for its security invariants. See ADR 0008 for the approved provider-neutral decision and restricted experiment scope; no live inference, fork or upstream submission. See [feasibility receipt](../verification/m5-accounting-feasibility.md) and [ADR 0006](0006-local-runtime-reference-integration.md).

## Proposed boundary

Prefer supported upstream Ollama functionality that prepares complete final text input before any truncation and consumes the exact prepared request with atomic identity/window checks. Investigate one deterministic text-only rendering mode, one configured verified model artifact, one slot and one outstanding request. The reference candidate is an installed small tool-capable model; no model-specific constants in core. Native chat and rendered completion paths differ; reject unverified modes, media, remote parents, dynamic rendering, unsupported schema and unresolved defaults. Do not call undocumented private runner routes directly from TakleBox, use debug render as a count API, weaken R10 or fall back to ordinary chat.

- Prepare: resolve model, defaults, renderer/parser and effective slot under a bounded lease; construct complete input through the actual generation input builder including system messages, tool definitions, history pairs, thinking framing, special tokens and backend overhead. Freeze final tokens and parser state or atomically revalidate exact final inputs before evaluation. No truncation/shift or hidden output cap.
- Return trusted input count, proven usable window, tool capability and short-lived single-use opaque handle bound to daemon incarnation, runner/slot, exact build/model/template/tokenizer, options and output reserve. Bind client-side to original immutable request, semantic pair identities, run/correlation and exact serialized provider body. Bounded private memory only; no raw prompts, tokens, handles or content hashes in ledger/logs.
- Admit: retain existing byte/deadline limits and complete-pair context packing, enforce input + full requested output reserve <= usable window and cumulative budget, then existing state/policy/registry rechecks and reservation. Output includes thinking/tool proposals. Missing or stale evidence denies generation; each repack needs fresh accounting.
- Consume once: atomically verify and invalidate handle on same held runner before evaluation; stale/replayed/expired/replaced request refused, no automatic fallback or retry. Release bounded resources on expiry, cancellation, failure and abandoned repacks. Preserve unknown outcomes and existing durable execution pipeline. A separate metadata check is insufficient to close the race.

First assess whether run-owned adapter state can satisfy current AccountingProvider and generate contracts, including cancellation and disposal. Only if not, propose a reusable provider lifecycle seam with service-neutral tests and no service-specific core changes. A server implementation and a TakleBox client are separate review boundaries.

## Design review deliverables

Trace exact version-pinned upstream source from request decoding through final renderer/tokenizer, runner scheduling and first evaluation. Identify minimal code changes for the shared builder and atomic consume, provenance and build/reproducibility requirements, bounded lease lifecycle, threat model, compatibility and license/dependency obligations, upgrade burden, maintenance owner and upstream prospects. Compare (A) supported upstream operation, (B) narrowly scoped pinned patch/fork, (C) dedicated single-model llama.cpp provider with equivalent invariants, (D) paired renderer/tokenizer with proof. Assess whether simpler immutable provider/runner constraints could prove equivalent behavior without a fork. Provider substitution required a maintainer decision; ADR 0008 records that approval without changing the required invariants. If maintenance or proof cost is excessive, recommend reconsideration rather than commit to a second product.

Return a proposed experiment plan with exact source/build selection, change surface, tests and resource/cleanup bounds. No upstream contact, fork, patch, dependencies, SDK changes, model copy/load, daemon startup or generation in this review. A later explicit approval must cover any such action. Preserve shared daemon, mounted-drive containment and local-only boundary. Independent offline CLI/inspection work may continue after this decision; live execution remains disabled.

## Experimental gates (all NOT RUN)

| Gate | Required evidence |
| --- | --- |
| E1 offline contract | Missing/malformed/expired/accounting unsupported, state/schema/policy drift, cumulative reservation and no refund; zero generation/dispatch on refusal. |
| E2 non-generating parity | After separate approved pinned build and isolated private model copy, compare full prepared tokens with final generation input builder stopped before evaluation. Include Unicode, role collation, empty fields, special markers, schemas, history/tool pairs, defaults and thinking; prove shared path or conservative invariant. |
| E3 limits | Actual effective usable slot window, exact fit and one-token overflow; no trimming/evaluation on refusal; repack and reaccount, changes to context/template/options invalidate. |
| E4 races and failure | Same-runner binding, stale identity/window/body/semantic request, duplicate consumer, deadline, cancellation and disconnect; no evaluation on refusal, cleanup and bounded diagnostics. |
| E5 live session | Separate authorization after E1-E4 and applicable operator gates; same ledger executor, real model allowed synthetic read and refused proposal, no refused dispatch, replay equivalence. |

Isolation experiment requires explicit approval for a private verified copy on mounted storage, egress-denied rootless process namespace, cloud disabled, no shared model writes, rechecked resources, and cleanup of only owned processes/files. No real credentials, remote MCP, deployment, settings change or new exception. Full public-history audit remains outstanding.

The first independent operator increment is [offline replay CLI](../verification/m5-offline-replay-cli.md); no provider or core modification and no live run. The design/security review is complete. [ADR 0008](0008-qualified-local-inference.md) records the maintainer's decision; [E1 offline candidate](../verification/m5-e1-prepared-contract.md) starts contract testing, not provider qualification.

## Subsequent deadline decision (2026-12-16)

[ADR 0010](0010-inference-admission-deadline.md) records the maintainer-approved replacement of physical first-computation expiry with atomic on-time admission, bounded cancellation/cleanup and rejection of late results. Earlier source-gate findings are historical under the former requirement, not qualification. Preserve all other invariants. Reassess the library-backed worker under the new contract; stock HTTP admission remains blocked. No build or live execution authorized.
