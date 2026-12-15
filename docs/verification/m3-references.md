# M3.1 scoped references and managed projection

Date: 2026-12-15. Status: merged and verified via PR #30; R07 partial.

Baseline ADR 0004 and merge recommendation amendment accepted via PR #29 on 2026-12-15 at 15:55:55 UTC. Head e4568c8387adf985122b617868759014e759d459 [CI 49581971151](https://github.com/ShadyLogic/TakleBox/actions/runs/49581971151) PASS; integrated dev b28cf5936238c7af4d930229c86949e3b57e1bc7 [CI 49582426855](https://github.com/ShadyLogic/TakleBox/actions/runs/49582426855) PASS. Both jobs, zero file differences; 105 tests/215 subtests, strict mypy 30 files, audits and clean wheel PASS.

## Contract

core/credentials.py defines frozen SecretScope (agent, exact ToolRef including server/schema, opaque destination, managed field), SecretRef (bounded opaque reference ID, positive generation, contract v1), and ManagedProjection (trusted declaration plus exact one reference per managed field). Reference IDs are caller-owned metadata, not values, not bearer tokens and not proof of authorization. Scope IDs bounded to 1024 characters, reference ID ASCII alphanumeric/underscore/hyphen up to 128 characters, generation 1 through signed 64-bit maximum, up to 64 unique managed fields. Unknown versions and boolean generations/versions reject. References are not accepted from model data. Caller must generate independent opaque IDs and provide trusted current reference identities; M3.2 store establishes actual freshness/revocation.

ManagedProjection retains authoritative schema digest and registry alias/ref, derives a closed nonsecret schema via existing project_flat_schema and removes only explicitly declared string fields and their required entries. An optional managed string is still managed and requires a reference. Other field descriptions are retained; entire untrusted tool-level description omitted for managed projection to minimize exposure. This is schema filtering, not arbitrary metadata sanitization. validate_nonsecret checks exact agent/tool/destination, current reference set including generation, and the reduced closed argument shape; missing or wrong bindings and model-supplied managed fields reject. No injection or real value representation. Final full schema validation after resolution is later. Existing M2 registry, policy, action digest, approval book and executor unchanged; this module is not wired into execution and grants no new capability. In particular the existing M2 path cannot be used as a credential-enabled path.

## Verification

| Gate | Expected evidence | Status |
| --- | --- | --- |
| Scoped reference | Bounds, immutable identity, wrong scope, unsupported versions, bool generation and stale generation | PASS |
| Managed projection | Exact authoritative ref, unchanged ordinary projection, required and optional managed strings removed, wrong/duplicate/missing bindings or unsupported schema denied | PASS |
| Nonsecret validation | Model-supplied managed fields, wrong scope, replacement/stale reference, malformed arguments rejected; matching current set independent of ordering | PASS |
| Regression | Existing M2 v1 behavior, SDK loopback and both locked CI jobs | PASS |

CI environment unchanged: GitHub-hosted Ubuntu, Python 3.12, uv 0.10.0 and committed lock. Unit fixtures use reference metadata and mock proposal strings only, no credential values, network or I/O. Static review only at authoring; no local Python 3.12 execution claimed. No dependencies, workflow or settings changes. M3.2 adds scoped store, resolution, reference-bound action/approval, capture and sanitization; M3.4 composes the existing executor. No live credentials, production store, durable state or deployment.

## Final M3.1 receipt

PR #30 head 92f2b91c20072cda8c03b04e305c19307c9b7174 [CI 49583175523](https://github.com/ShadyLogic/TakleBox/actions/runs/49583175523) PASS; integrated dev 7e339b032cd6d888e018a2da93d06752af4730f6 [CI 49583651197](https://github.com/ShadyLogic/TakleBox/actions/runs/49583651197) PASS. Both jobs, zero file differences; 112 tests/256 subtests, strict mypy 32 files, Ruff, audits and clean wheel PASS. Synthetic scope only.
