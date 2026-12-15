# M3.3a verified state and dispatch intent contracts

Date: 2026-12-15. Status: merged and verified via PR #34; R08/R09 partial.

Baseline 8cb64a54097d769d97fcc9064ad225e2115e3d7f, [CI 49587889793](https://github.com/ShadyLogic/TakleBox/actions/runs/49587889793) PASS; [M3.2c receipt](m3-capture.md) records exact candidate and integration.

## Contract

core/state.py introduces frozen versioned snapshots scoped to agent/server/destination, bounded trusted named boolean/integer facts and opaque scoped references with source run/action provenance, plus typed deltas. No arbitrary result strings, raw values or raw payloads are accepted as fact values. Names and identities are trusted bounded metadata; not a general-purpose sanitizer. Snapshot versions increment only on verified application change. A matching terminal with application success and state_changed true requires a nonempty delta; all other outcomes must leave state unchanged. No protocol-only success or UNKNOWN can advance state. Optimistic version, exact scope, correlation, action key and UTC ordering must agree. Upserts replace facts and reference identities within the exact scope; explicit state deletion and richer state vocabulary are deferred. Revoked references cannot be resolved in the current store even if recorded historically.

DispatchIntent.from_action records action digest (nonsecret arguments and reference metadata), exact tool/schema, scope/config/policy versions, run/action/call IDs, expected state version, operation correlation, UTC time and matching approval identity if applicable. It requires current state version and already committed references; missing or staged-only references block. Mutations and credential-bearing actions require matching approval evidence; destructive actions deny. Approval record is evidence only, not a bearer token; the executor must independently enforce policy, approval consumption/expiry, current store and cancellation. Intent construction is not dispatch permission.

StateStore is a synchronous serial port, load/begin/commit/unresolved. Implementations must enforce durable intent before send, unique action/call identities, expected state version, atomic terminal+delta and blocking pending or UNKNOWN intent. This PR implements contracts and pure transition only. No database adapter, event ordering/sequence, persistence, replay, crash recovery or dispatch changes; M3.3b adds SQLite, M3.4 composes the executor and M3.5 adds reconciliation. A matching typed record is not independent evidence of remote truth. No production guarantees.

| Gate | Expected evidence | Status |
| --- | --- | --- |
| State | Scoped immutable facts and refs with source provenance, bounded values, duplicate/version rejection | PASS |
| Transition | Verified application change only, no protocol/UNKNOWN advancement, optimistic and exact context checks | PASS |
| Intent | Committed reference gate, matching approval evidence, destructive denial and stale state rejection | PASS |
| Regression | Both unchanged locked CI jobs, M2/M3 tests | PASS |

GitHub-hosted Ubuntu, Python 3.12, uv 0.10.0, committed lock. Synthetic metadata only; no real secrets, network or I/O. Static review/line length checks; local locked execution NOT RUN. No dependency, CI or repository settings changes.

## Final M3.3a receipt

PR #34 head 1ba8ff875257e74e5fd9dd3aaf6a799e8d6373a1 [CI 49588578544](https://github.com/ShadyLogic/TakleBox/actions/runs/49588578544) PASS; integrated dev bc89233fc776fd4a48c939dbeccfbd6595601cec [CI 49588745765](https://github.com/ShadyLogic/TakleBox/actions/runs/49588745765) PASS. Both jobs, zero file differences; 135 tests/319 subtests, strict mypy 40 files, Ruff and both audits PASS. Synthetic scope only.
