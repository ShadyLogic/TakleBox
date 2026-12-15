# M3.5a conservative pending-intent recovery

Date: 2026-12-15. Status: candidate, R09 partial; candidate CI NOT RUN.

Baseline cb31f92b088db2da34e662ee0f7adbe843b8cd99, [CI 49600537771](https://github.com/ShadyLogic/TakleBox/actions/runs/49600537771) PASS, 160 tests/323 subtests. See [M3.4c receipt](m3-application-capture.md) and [ADR 0004](../decisions/0004-credentials-state.md).

Split M3.5 into recovery then explicit reconciliation. StateStore.recover(scope, observed_at) is a trusted serial restart/new-run boundary. Under BEGIN IMMEDIATE, validate exact stored intent and expected snapshot version; atomically mark PENDING as UNKNOWN with original context/key, evidence NONE, unknown effect, empty delta and UTC observation time. Preserve existing UNKNOWN terminal without rewriting it, do not change snapshot or clear the block. The controlled executor invokes recovery once before initial inference, not during an active dispatch. Any unresolved scope stops DENIED; other scopes remain isolated. Opening SQLite alone preserves evidence without claiming exclusive ownership; the trusted owner must invoke recovery before new execution. No schema migration, live observations, automatic retry or cleanup. Concurrent active writers/runs are unsupported; a caller must establish exclusive serial ownership before recovery.

| Gate | Expected evidence | Status |
| --- | --- | --- |
| Recovery | Pending becomes UNKNOWN with original identity; repeated recovery preserves terminal | NOT RUN |
| Isolation | Unrelated scope untouched; duplicate dispatch and late commit blocked | NOT RUN |
| Rollback | Timestamp mismatch and injected write failure leave pending and blocked | NOT RUN |
| Abrupt process exit | Child exits without close after durable intent, after synthetic send marker, and after committed terminal; first two UNKNOWN, last remains SUCCESS | NOT RUN |
| Engine | Reopened pending intent blocks new provider and transport calls, records UNKNOWN | NOT RUN |
| Regression | Existing controlled, state, capture and SDK tests | NOT RUN |

Subprocess tests model process exit at committed boundaries, not arbitrary power failure, filesystem fault, actual remote execution or mid-transaction kill. SQLite DELETE journal/FULL synchronous remains unchanged. M3.5b must add reviewed recorded-evidence reconciliation preserving original UNKNOWN with separate linked transition, current version and no retry. Missing secret after restart remains unusable; broader crash/canary security matrix required in M3.6. Static review and line lengths only; pinned Ruff and locked tests unavailable locally. Hosted Python 3.12/uv 0.10.0 locked CI required.
