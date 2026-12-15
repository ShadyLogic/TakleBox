# M3.4b managed reference dispatch

Date: 2026-12-15. Status: candidate, R07-R09 partial; candidate CI NOT RUN.

Baseline 90e5eca72049e9724a4603dde1e61404eb63e761, [CI 49597109547](https://github.com/ShadyLogic/TakleBox/actions/runs/49597109547) PASS. See [M3.4a receipt](m3-durable-executor.md), [ADR 0004](../decisions/0004-credentials-state.md).

Optional trusted SecretStore requires StateStore. Expose managed projections only when exact current metadata is committed in the scoped snapshot; suppress managed schema fields and description. Reject model override and transformed managed arguments. Compare projected reference set at preparation; check committed state, policy and current metadata after review and after durable intent. Resolve only after approval consumption and intent; validate complete authoritative schema and recheck intent/state/policy/metadata, approval expiry, cancellation and deadline before the one existing transport invocation. Full wire arguments are short-lived and never used for action digest or persistence. On resolver failure no send, record local refusal if possible. No new executor or bypass.

Credential-enabled runs publish only fixed protocol status with empty data, even for non-managed calls, to avoid raw-field echoes prior to typed capture integration. This is a deliberately restrictive intermediate step, not a universal redaction guarantee. Existing secret-free callers without SecretStore retain M2 behavior. No application classification or capture here; tests seed references with explicit synthetic application evidence. M3.4c must add independent classification, typed sanitized output, verified capture and end-to-end capture then use. M3.5 recovery and M3.6 full canary matrix remain pending. Trusted serial fixture scope, no real credentials, production vault, parallel execution, dependency or workflow changes.

| Gate | Expected evidence | Status |
| --- | --- | --- |
| Managed use | Committed/current ref, hidden schema, approval and intent before resolve, correct wire arguments, protocol terminal | NOT RUN |
| Echo suppression | No selected raw result, synthetic canary absent from messages/report/review repr and SQLite file | NOT RUN |
| Missing/stale | Orphan and rotated refs excluded; model override rejected before review | NOT RUN |
| Freshness | Rotation during review and failed resolution prevent send | NOT RUN |
| Regression | Existing controlled/fixture/SDK tests | NOT RUN |

Static review and line-length checks only, locked tests and pinned Ruff unavailable locally. GitHub-hosted Ubuntu Python 3.12, uv 0.10.0, unchanged committed lock.
