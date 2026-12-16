# Execution, state and ledger

Status: [M2 accepted and promoted](../verification/m2-acceptance.md); one controlled synthetic loop implements validation, policy, approvals and budgets. M3.2 credential contracts, store, reference approval and capture are individually verified; M3.3a typed state and intent contracts are verified; M3.3b verified a separate SQLite durable state/intent adapter with atomic terminal and state updates. [M3.4a](../verification/m3-durable-executor.md) composes the optional nonsecret state port in the single controlled executor. [M3.4b](../verification/m3-managed-executor.md) verifies managed dispatch with committed references. [M3.4c](../verification/m3-application-capture.md) verifies application classification, staged capture and atomic verified terminal/delta commit before publication. [M3.5a](../verification/m3-pending-recovery.md) verifies conservative pending-intent recovery. [M3.5b](../verification/m3-reconciliation.md) verifies explicit trusted recorded-evidence reconciliation, with historical UNKNOWN preserved, separate linked review, exact version and facts-only update. Full ledger remains proposed; see [ADR 0004](../decisions/0004-credentials-state.md). The runtime is authoritative about recorded observations, not omniscient about external effects.

## M1 fixture subset
A trusted caller owns the connected transport and registry and supplies independent fixture read-only grants bound to exact references; ordinary YAML grants and server annotations do not authorize execution. At most one proposal per generation, one granted server namespace, no retries, stop on first failure. Validate the restricted projected and effective flat schemas, reject extra arguments, check call IDs and bound time, per-generation output tokens, admitted dispatches and approximate context/result bytes. Only selected scalar structured result fields return to the model with protocol-only status; raw content is not forwarded. Reports keep in-memory outcomes and separately labeled unverified model text. Ambiguous transport or tool errors stop UNKNOWN; cancellation propagates without retry. Durable intent, full approval binding, verified domain effects, full token accounting, production redaction and recovery remain later gates. See [engine verification](../verification/m1-engine.md).

M2.1 replaced the fixture-only private validation helpers with shared schema validation; projected and effective checks remain independent before dispatch. Canonical schema and argument limits are each 65536 bytes. See [M2.1 verification](../verification/m2-validation.md). Trusted preparation, policy, approval and budget composition remain later M2 increments.

M2.2 adds immutable action identity and trusted policy evaluation without changing the fixture dispatch path. See [M2.2 verification](../verification/m2-policy.md). M2.3 adds bounded in-memory approval binding and single-use consumption; see [M2.3 verification](../verification/m2-approval.md). M2.4 adds cumulative resource reservations, proposal/dispatch accounting, deadline/rate guards and sticky cancellation; see [M2.4 verification](../verification/m2-budget.md). M2.5 composes the controlled synthetic execution path and pre-dispatch integration, with run_fixture delegating rather than bypassing policy; see [M2.5 verification](../verification/m2-controlled-execution.md). Actual operator interface, durable state and live execution remain pending.

## Pipeline
1. Reserve budget, resolve exact registered tool and snapshot version. Validate projected arguments; forbid managed secret fields.
2. Apply trusted integration preparation and prerequisite checks. Validate nonsecret effective arguments and secret references; check final destination, effects and policy.
3. Obtain single-use approval where required, binding effective action digest, server/tool/schema, state/config versions, secret reference versions and expiry. Show sanitized effective arguments. Any relevant change invalidates approval.
4. Persist dispatch intent before sending; never dispatch if ledger unavailable. Resolve scoped secrets just in time, validate final arguments and recheck policy, state, deadline and cancellation before sending.
5. Execute with deadline. Distinguish protocol receipt from domain outcome; classify errors, extract credentials to secret store, sanitize and bound result.
6. Atomically commit terminal event and verified state delta. If commit fails after dispatch, stop and reconcile on recovery. Deliver sanitized result to model, including authoritative status, error and evidence level.

## Outcomes
| Status | Semantics |
| --- | --- |
| SUCCESS | Verified application success when contract supplies evidence; generic protocol success is marked protocol-only and cannot assert domain effects |
| REJECTED | Remote service definitively rejected action |
| DENIED | Operator or policy refused action, no dispatch |
| INVALID | Local schema/prerequisite invalid, no dispatch |
| TIMEOUT | Deadline before dispatch or confirmed no effect; ambiguous post-dispatch timeout is UNKNOWN |
| UNAVAILABLE | Dependency unavailable before dispatch or confirmed no execution |
| UNKNOWN | Dispatch possible but effect not established; stop/reconcile, no blind retry |

Use evidence level NONE, PROTOCOL or APPLICATION and state_changed true/false/null. Generic protocol-only success cannot advance domain state. Store underlying cause (including timeout) separately. A skipped approval is DENIED, not success. Do not count messages until confirmed by server. Read-only retries may be bounded with backoff and explicit idempotency classification; do not infer idempotency from model or server annotations alone.

## Ledger
Append events for PROPOSED, VALIDATED, APPROVAL_DECIDED, DISPATCH_INTENT, RESULT_CLASSIFIED and terminal COMMITTED/STOPPED. Include event ID, run/agent ID, UTC timestamp, sequence, action ID, server/tool, schema/config versions, sanitized argument digest, status/cause/evidence, source event references and state version. Never persist raw secrets or unredacted provider/tool payloads. For secret capture failures after dispatch, retain only sanitized evidence and stop for recovery.

Example terminal event:
```json
{"version":1,"event_id":"evt-1042","run_id":"run-002","agent_id":"honest-coward","tool":"divebots/divebots_get_engraved","status":"REJECTED","error_code":"NEED_THREE_LINES","evidence":"APPLICATION","state_changed":false}
```

## Recovery and context
On crash after dispatch intent without terminal result, mark UNKNOWN and reconcile using approved read-only checks or human review. SQLite transaction commits terminal result and state together; secret storage may be separate, so use references, explicit pending capture and fail closed on missing secret. Do not imply exactly-once remote execution. Persist state separately from conversational history; replay reducers on sanitized recorded results, never reexecute real calls.

Allocate context to system policy, identity, relevant schemas, verified state, recent paired turns, retrieved memory and external data. Reserve generation headroom; use provider accounting or conservative estimates. Bound large responses by bytes/events, keep error/status and provenance; do not silently truncate credentials before extraction or discard required evidence. If mandatory context does not fit, stop with diagnostic rather than sending an oversized request. Reports cite ledger event IDs, distinguish observed actions from creative narration, and disclose UNKNOWN outcomes.

## Limits
Run budgets include attempted and dispatched calls, consecutive errors, elapsed wall time, token estimate, result bytes and rate limits; cancellations stop new dispatches and reconcile in-flight actions. Exceeding limits must never implicitly authorize cleanup writes. Operator may approve bounded continuation under policy.

## M4 design and implementation

[ADR 0005](../decisions/0005-ledger-context-replay.md) proposes typed lifecycle records and same-store atomic event/state persistence, bounded deterministic context, offline evidence replay and restore. It does not change existing runtime authority or claim M4 implemented. Legacy M3 records remain explicitly partial evidence, not reconstructed full ledger history. M4 acceptance NOT RUN.

M4.4b candidate reports original terminal and separately linked recovery/review observations, incomplete prefixes and pre-ledger gaps. Intent is not invocation; protocol evidence is not application success. See [offline replay](../verification/m4-replay.md).

Inference admission is not tool authorization. [ADR 0010](../decisions/0010-inference-admission-deadline.md) permits residual late physical computation only after valid on-time admission; late/canceled output cannot progress to proposal/dispatch. Existing action approvals, deadlines, intent and UNKNOWN semantics are unchanged.
