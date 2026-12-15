# M3.4c application evidence and capture integration

Date: 2026-12-15. Status: candidate, R07-R09 partial; candidate CI NOT RUN.

Baseline 3ef3f9824bd0a272682bf6e87ece48102903bb0e, [CI 49598106129](https://github.com/ShadyLogic/TakleBox/actions/runs/49598106129) PASS. See [M3.4b receipt](m3-managed-executor.md), [ADR 0004](../decisions/0004-credentials-state.md).

Exact trusted ApplicationContract binds agent/server/destination/tool/schema and integration_version to a deterministic local classifier. Classifier receives nonsecret effective action and raw correlated result, returns typed ApplicationObservation with outcome and optional trusted facts. Validate exact correlation, APPLICATION evidence, success/rejection, explicit boolean change, contradiction with protocol error, and bounded structured input. Unknown/malformed/contradictory responses stop UNKNOWN; explicit application rejection commits no delta and stops REJECTED. Generic protocol receipt remains protocol-only. Trusted classifier must map fixed sanitized fact names and values, not encode secrets; no sandbox against malicious trusted code.

Optional CapturePlan requires state/store, exact scope/source and an existing non-destructive managed target grant and string schema field before send. After verified success/change, stage through existing selected-field sanitizer and store, with known injected values from this invocation; only the capture boundary contributes references to StateDelta. Commit terminal and delta atomically before model publication, and re-read current policy/state before projecting a captured reference on a later turn. On staging/commit failure stop UNKNOWN without retry; an orphaned secret-store reference is not authority. Noncapture calls in credential-enabled runs remain status-only. For capture in a scope with previous committed references, suppress selected data entirely (no unauthorized resolution of other credentials for redaction). In a scope with no prior references, allow reviewed typed selected output with known-value echo rejection. No universal redaction or cross-scope arbitrary-secret detection claim. Full wire arguments and current resolved values remain transient trusted data. No parallel executor or changes to legacy no-contract callers.

| Gate | Expected evidence | Status |
| --- | --- | --- |
| Capture then use | Real temporary SQLite reference and fact commit before next projection and result; exact reviewed managed use in same run | NOT RUN |
| Failure | Ambiguous, contradictory and known-value echo responses stop UNKNOWN, no reference or state advance | NOT RUN |
| Rejection | Verified no-effect rejection commits terminal without capture or state advance | NOT RUN |
| Atomicity | Inject commit failure after store put, orphan not committed, pending blocks next run | NOT RUN |
| Authorization | Missing managed target grant and stale integration version prevent review/send | NOT RUN |
| Regression | Prior SDK, policy, budget and executor tests | NOT RUN |

Static review and line-length checks only. Local pinned Ruff and locked tests unavailable; hosted Python 3.12/uv 0.10.0 locked CI required. No live service, production vault, crash/reconciliation or comprehensive canary guarantee. M3.5 and M3.6 remain required.
