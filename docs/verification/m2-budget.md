# M2.4 run-owned execution budgets

Status: candidate. R06 partial implementation; exact candidate and integration CI NOT RUN at authoring.

Baseline PR #22 head 0ffb01abdb5823654be50eaec656ce7ca6813a9d passed [CI 49407579202](https://github.com/ShadyLogic/TakleBox/actions/runs/49407579202); integrated dev 66558e45607204ffbec9c6b06896ab49b010d262 passed [CI 49407727462](https://github.com/ShadyLogic/TakleBox/actions/runs/49407727462). Both jobs passed; zero file differences.

## Contract

core/budget.py introduces immutable BudgetLimits and BudgetUsage, typed BudgetStop and a serial run-owned RunBudget. It has no provider, transport or approval authority and does not sleep, retry or perform I/O. Stop reasons latch; further operations fail closed. Cancellation is explicit and sticky, with no refund of in-flight reservations. The caller must propagate asyncio task cancellation, apply the returned absolute monotonic deadline to I/O and stop/classify possible external effects as UNKNOWN after ambiguous dispatch. The budget alone cannot interrupt an operation or enforce a transport's deadline.

Default limits: 9 inference turns, 8 observed proposals, 8 dispatch attempts, 3 consecutive errors, 32768 cumulative reserved tokens, 1024 output tokens per generation, 65536 context bytes and 65536 normalized result bytes, 60-second run duration, 15-second operation timeout and 0.25-second minimum interval between dispatch starts. The effective run deadline is the earlier of the caller deadline and the duration cap; operation deadlines are clamped to it. Reaching a deadline exactly is a refusal. Invalid or backwards clocks terminate the run. Rate limiting is minimum spacing (not a burst/token bucket); early dispatch attempts stop instead of waiting.

Inference reserves the caller's trusted positive conservative input-token bound and requested output tokens before generation; no refunds, even when provider reports lower usage or omits usage. Missing/invalid bounds prevent generation. Reported counts must be actual integers in their respective reservation ranges; missing counts keep the full reservation charged. The executor must establish a defensible bound for its supported provider/serialization; reported usage is not proof that a real provider obeyed the bound. No unsupported real-model hard-token-cap claim.

All observed proposals are counted, including denied/invalid proposals and over-limit batches. A single proposal creates one pending dispatch allowance; it is burned on refusal or reservation, and multi-proposal batches create none. This is accounting, not authorization. The executor still owns unique action/call IDs and checks policy, exact action approval and destination. Preflight checks do not reserve; reserve_dispatch checks again immediately before the send. Failed in-flight dispatch terminates the budget rather than reopening its allowance. Result and context byte guards operate on caller-supplied normalized/serialized sizes, not inbound preparse network data. Reservations remain charged after errors; only caller-classified successful action resets consecutive errors. No refunds or automatic retries.

M2.5 must compose these guards with policy and approval in one synthetic executor, including deadline/cancellation rechecks after operator interaction and immediately before sending. Existing M1 fixture loop is unchanged. Durable state, reconciliation, real-provider accounting guarantees and isolation remain outside this increment.

## Verification

| Gate | Expected evidence | Status at authoring |
| --- | --- | --- |
| Cumulative reservation | Exact limits, missing/low usage, invalid usage and absent input bounds | NOT RUN |
| Proposal and error accounting | Denied/over-limit proposals, no reusable dispatch allowance, error threshold/reset | NOT RUN |
| Dispatch guards | Rate spacing, attempt limit, failed in-flight dispatch terminal | NOT RUN |
| Time and cancellation | Absolute run and operation deadlines, invalid clocks, sticky cancellation | NOT RUN |
| Byte and sequence limits | Context/result caps, overlapping operations, invalid limits | NOT RUN |
| Regression | Both existing locked CI jobs and unchanged fixture behavior | NOT RUN |

Use existing GitHub-hosted Ubuntu, Python 3.12, uv 0.10.0 and committed lock. Record exact candidate and integrated SHA/run evidence. No dependencies or workflow changes. Next M2.5 controlled synthetic execution composition, followed by M2.6 security verification and acceptance.
