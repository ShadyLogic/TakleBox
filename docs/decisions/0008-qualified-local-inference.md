# ADR 0008: Qualify local inference, not an engine name

Date: 2026-12-16. Decision: maintainer-approved in conversation; repository amendment candidate. Supersedes the Ollama-specific M5 requirement in [ADR 0006](0006-local-runtime-reference-integration.md) and R12, not the security invariants of [ADR 0005](0005-ledger-context-replay.md) or [ADR 0007](0007-prepared-local-inference.md).

## Decision and scope

Require at least one verified local, cloud-independent provider on BLOCBIRD through the existing ledger-enabled executor before M5.2/M5.3 acceptance and Divebots implementation. Configure provider and model; do not introduce engine-specific core logic. Retain the existing Ollama adapter and unsupported accounting result until it qualifies. Prefer supported upstream features, do not maintain an inference-engine fork. The maintainer approved E1 offline contract testing and a restricted standalone llama.cpp proof of feasibility. This is not approval of a live inference session or a qualified production provider.

The operator-supplied ADR 0007 review is complete; it reviewed dev 573abc28b46786aa4d985a25a1e9ffc8c589c405 and both jobs on CI 49722458900. No host experiments, builds, model loads or runtime changes were performed. Its candidate source lead is standalone llama.cpp b12973 at 59b716523f1ba73be12a9f0f51eb4c072b7fa523. The native chat counter and generation builder reportedly share rendering/tokenization for deterministic text. This is source evidence only, not attestation of an installed binary or proof of equality for accepted requests. The stock API lacks server-side single-use admission and expiry at first evaluation for queued work. A fixed process alone cannot establish the missing guarantee. Preserve R06/R10, no exceptions.

## Path forward

- A: retain supported upstream Ollama operation as a future route, no assumed delivery date.
- B: reject a maintained engine fork as project direction.
- C: investigate an isolated immutable standalone llama.cpp provider first. Use one audited deterministic native text template/model, one process/slot/client, no replacement or reconnect, frozen request bytes and semantic identity, trusted effective window, no truncation/shift, no implicit fallback. Prove exact count/upper bound and admission/expiry semantics before enabling generation.
- D: do not adopt a paired independent renderer/tokenizer without rigorous parity and execution binding; not preferred.

A one-shot client can prevent duplicate trusted sends, but does not establish server rejection of expired queued work. If the required expiry and same-runner guarantees cannot be demonstrated, stop and record BLOCKED. Do not redefine deadlines, silently waive E4 or use post-generation token counts as admission evidence. No upstream submission, production fork, dependency or SDK changes implicit. Retain [E1-E5 gates](0007-prepared-local-inference.md), including separate live E5 authorization and existing CLI/security/recovery requirements.

## Restricted proof and stop/go review

First [E1 offline fixture contract work](../verification/m5-e1-prepared-contract.md) with existing ports and run-owned provider lifetime. This is deliberately not a real backend. In parallel prepare a bounded source/build/diagnostic plan for C from the previous operator report, including license obligations, source provenance, exact pinned standalone backend and deterministic template, actual slot capacity and zero-evaluation instrumentation. Scope the proof to one installed artifact candidate, a verified private read-only model view or verified copy, CPU-first if practical, one slot and a supervised disposable worker. Proposed initial requested context 4096, output 256, preparation <= 5 seconds and remaining deadline, cleanup grace 5 seconds and session cap 15 minutes are planning bounds, not token capacity evidence. All generated files on mounted storage, rootless egress denial, no shared daemon/model changes, no credentials or external MCP.

Restricted feasibility is approved in principle; any dependency/source build, model staging/loading or daemon launch must be covered by a concrete reviewed experiment plan with exact actions, resource bounds, provenance and cleanup. No prompt evaluation (including warmup or zero-output generation) in non-generating proof. No production engine patch, service modification or live generation authorized. Return PASS/BLOCKED/NOT RUN per E2-E4 invariant; stop if a custom engine is necessary. E5 requires separate explicit authorization after all gates. Assign provider maintenance responsibility before qualification; requalify on relevant binary/model/template/config changes. Independent offline CLI work continues. Full public-history exposure audit remains outstanding.

## Pinned candidate source disposition (2026-12-16)

The maintainer-approved [remote source review](../verification/m5-llama-cpp-source-gate.md) authenticated the GitHub revision and confirmed the stock native text chat path lacks the required atomic prepared-request consumption and queued expiry before first evaluation. Stop at source gate BLOCKED; E2-E4 experiments NOT RUN and E5 BLOCKED. No build, launch, fork or relaxed gate. Provider-neutral architecture remains accepted. Any alternative, including a supported library with a harness-owned evaluation boundary, requires a distinct reviewed design and evidence plan; no alternative selected or implementation authorized here.

[ADR 0009 proposal](0009-library-backed-worker-review.md) sets out the distinct library-backed worker design and source-review gate for maintainer consideration. It does not supersede the accepted invariants, qualify a library or authorize source acquisition, implementation or host experiments.

## Subsequent deadline decision (2026-12-16)

[ADR 0010](0010-inference-admission-deadline.md) records the maintainer-approved replacement of physical first-computation expiry with atomic on-time admission, bounded cancellation/cleanup and rejection of late results. Earlier source-gate findings are historical under the former requirement, not qualification. Preserve all other invariants. Reassess the library-backed worker under the new contract; stock HTTP admission remains blocked. No build or live execution authorized.
