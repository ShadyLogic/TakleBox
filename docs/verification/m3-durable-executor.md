# M3.4a durable secret-free dispatch integration

Date: 2026-12-15. Status: candidate, R08/R09 partial; candidate CI NOT RUN.

Baseline d3e79f89ae4993f32d171a7b8ef79994cd0f7821, [CI 49594646019](https://github.com/ShadyLogic/TakleBox/actions/runs/49594646019) PASS. See [M3.3b receipt](m3-sqlite-state.md) and [ADR 0004](../decisions/0004-credentials-state.md).

Split M3.4 into durable secret-free dispatch first, managed credential projection/resolve and verified classification/capture thereafter. Existing run_controlled remains the sole transport invocation path; run_fixture remains compatible. Optional trusted serial StateStore checks scope, current numeric version and unresolved intent before inference and again before dispatch. Approval record is retained as evidence only after single-use consumption. Reserve budget, persist exact intent, recheck snapshot, intent, policy, approval expiry, deadline and cancellation before one send. If begin fails, no transport invocation. Report dispatched counts actual transport invocations; budget dispatches count nonrefundable reservations even if begin fails. No new policy authority from storage.

Generic protocol success commits an empty delta and does not advance domain state. Commit before publishing a result to the model. Pre-send refusals are recorded if possible; post-send timeout, error or cancellation records UNKNOWN if possible and stops. If terminal commit fails, no retry or result publication; report UNKNOWN after dispatch, retain pending or already committed evidence for later recovery. Unknown or pending scope blocks subsequent runs. Existing synthetic selected-result rendering remains unchanged; no managed values enabled and no application classifier or capture integration in this increment. No live credentials, parallel executor, storage import in core, dependency or CI change.

| Gate | Evidence | Status |
| --- | --- | --- |
| Ordering | Real temporary SQLite intent observed at send, terminal at next provider generation | NOT RUN |
| Begin failure | Zero transport invocations | NOT RUN |
| Commit failure | UNKNOWN, no publication, pending intent survives reopen and blocks run | NOT RUN |
| Freshness | Policy changes after begin, durable refusal, zero send | NOT RUN |
| Timeout | UNKNOWN durable record, no delta or retry | NOT RUN |
| Regression | Existing controlled/fixture and SDK checks | NOT RUN |

GitHub-hosted Ubuntu, Python 3.12, uv 0.10.0, locked graph. Static review only; local pinned Ruff and locked execution NOT RUN. Trusted serial state and synthetic evidence only. M3.4 remaining credential boundaries, M3.5 process crash/reconciliation and M3.6 full canary scan still NOT RUN.
