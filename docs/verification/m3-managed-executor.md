# M3.4b managed reference dispatch

Date: 2026-12-15. Status: merged and verified via PR #37, R07-R09 partial.

Baseline 90e5eca72049e9724a4603dde1e61404eb63e761, [CI 49597109547](https://github.com/ShadyLogic/TakleBox/actions/runs/49597109547) PASS. See [M3.4a receipt](m3-durable-executor.md), [ADR 0004](../decisions/0004-credentials-state.md).

Optional trusted SecretStore requires StateStore. Expose managed projections only when exact current metadata is committed in the scoped snapshot; suppress managed schema fields and description. Reject model override and transformed managed arguments. Compare projected reference set at preparation; check committed state, policy and current metadata after review and after durable intent. Resolve only after approval consumption and intent; validate complete authoritative schema and recheck intent/state/policy/metadata, approval expiry, cancellation and deadline before the one existing transport invocation. Full wire arguments are short-lived and never used for action digest or persistence. On resolver failure no send, record local refusal if possible. No new executor or bypass.

Credential-enabled runs publish only fixed protocol status with empty data, even for non-managed calls, to avoid raw-field echoes prior to typed capture integration. This is a deliberately restrictive intermediate step, not a universal redaction guarantee. Existing secret-free callers without SecretStore retain M2 behavior. No application classification or capture here; tests seed references with explicit synthetic application evidence. M3.4c must add independent classification, typed sanitized output, verified capture and end-to-end capture then use. M3.5 recovery and M3.6 full canary matrix remain pending. Trusted serial fixture scope, no real credentials, production vault, parallel execution, dependency or workflow changes.

| Gate | Expected evidence | Status |
| --- | --- | --- |
| Managed use | Committed/current ref, hidden schema, approval and intent before resolve, correct wire arguments, protocol terminal | PASS |
| Echo suppression | No selected raw result, synthetic canary absent from messages/report/review repr and SQLite file | PASS |
| Missing/stale | Orphan and rotated refs excluded; model override rejected before review | PASS |
| Freshness | Rotation during review and failed resolution prevent send | PASS |
| Regression | Existing controlled/fixture/SDK tests | PASS |

Static review and line-length checks only, locked tests and pinned Ruff unavailable locally. GitHub-hosted Ubuntu Python 3.12, uv 0.10.0, unchanged committed lock.

## Final M3.4b receipt

PR #37 head 9a3ce8e7eae163c745ed78c613ff1da7f896b2d8 [CI 49597913201](https://github.com/ShadyLogic/TakleBox/actions/runs/49597913201) PASS; integrated dev 3ef3f9824bd0a272682bf6e87ece48102903bb0e [CI 49598106129](https://github.com/ShadyLogic/TakleBox/actions/runs/49598106129) PASS. Both jobs, zero file differences, 152 tests/323 subtests, strict mypy 43 files, Ruff and both audits PASS.
