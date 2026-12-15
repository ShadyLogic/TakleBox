# M3.5b reviewed recorded-evidence reconciliation

Date: 2026-12-15. Status: merged and verified via PR #40, R09 partial.

Baseline 1e128e43fb23a7520633da59a832a1416d28917f, [CI 49610708711](https://github.com/ShadyLogic/TakleBox/actions/runs/49610708711) PASS, 163 tests/326 subtests. See [M3.5a receipt](m3-pending-recovery.md) and [ADR 0004](../decisions/0004-credentials-state.md).

ReconciliationRecord represents explicit trusted local reviewer input on already-recorded synthetic application evidence, not an authenticated reviewer service or evidence acquisition mechanism. Bind original key/context, action digest, exact scope, expected state version, unique evidence ID, reviewer ID, UTC observation and review times. Only conclusive APPLICATION success or no-effect rejection, with consistent typed facts and change flag, is accepted. Observed evidence must follow the historical UNKNOWN and review must follow observation. This deliberately narrow interface cannot add or rotate references: missing credentials require separately authorized capture later. No free-form evidence body, raw payload, secret values, model-selected reviewer or automatic mutation retry. Caller must supply reviewed sanitized identifiers and facts from trusted evidence; no sandbox or cryptographic evidence/authentication claim.

StateStore.reconcile(record) atomically appends one linked reconciliation and updates the optimistic snapshot. Original action row and UNKNOWN terminal remain unchanged; facts retain original action key as provenance linked to the separate review record. Same original action/call cannot be sent again. Evidence IDs cannot be reused. Inconclusive evidence or transaction failure retains block. Only validated historical reconciliation records clear the block; recover and begin share the same transactional unresolved check. Separate SQLite schema v2 table, exact v1 schema validation and transactional additive migration; original rows and payloads retained. Replace original partial index with a unique pending-only index, enforce one unresolved intent including unreconciled UNKNOWN through BEGIN IMMEDIATE and validated history. Serial ownership still required; historical scope scans are intentionally simple until M4 ledger/index work. Unknown schema versions fail closed. No downgrade or migration of arbitrary malformed schemas. Back up the database before opening with the new version; prior v1 binaries reject v2. No deployment or host database migration performed.

| Gate | Expected evidence | Status |
| --- | --- | --- |
| Verified change | Atomic facts and review record, historical UNKNOWN unchanged, reopen and fresh action allowed | PASS |
| Negative evidence | Protocol-only, missing reviewer, reference injection, wrong digest/scope/version, stale observation denied | PASS |
| No effect and replay | Rejection leaves version unchanged; repeated review and evidence ID reuse blocked | PASS |
| Durability | Inject write failure, verify rollback; corrupt reconciliation cannot unblock scope | PASS |
| Compatibility | Exact v1 schema migration retains pending intent; unsupported schema refused | PASS |
| Engine | Reopened UNKNOWN blocks until explicit reconciliation; new run with no proposal completes without replay | PASS |
| Regression | Existing controlled, capture, recovery and SDK tests | PASS |

Static scope and line-length review only; pinned Ruff and locked execution unavailable locally. Hosted Ubuntu Python 3.12/uv 0.10.0 locked CI required. M3.6 full negative security/durability matrix, missing-reference restart tests and acceptance remain pending. Detailed ADR/interface/execution-state/test-strategy status links to be synchronized in M3.6; this receipt defines the new port and migration contract.

## Final M3.5b receipt

PR #40 head 9ce17b836aba4eee2f219169a7026fc9e38cf69d [CI 49612059050](https://github.com/ShadyLogic/TakleBox/actions/runs/49612059050) PASS; integrated dev c2b173234dca06cdd38bd193b098e9cf8d33d3b5 [CI 49612974443](https://github.com/ShadyLogic/TakleBox/actions/runs/49612974443) PASS. Both jobs, zero file differences, 169 tests/330 subtests, strict mypy 44 files, Ruff and both audits PASS.
