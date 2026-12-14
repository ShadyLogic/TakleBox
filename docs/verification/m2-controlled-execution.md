# M2.5 controlled synthetic execution

Status: candidate. R03-R06 composition; exact candidate and integration CI NOT RUN at authoring.

Baseline PR #23 initial head 637ae15e9ba350602c96ca6c1bdb12b2c87e3519 failed [CI 49408331635](https://github.com/ShadyLogic/TakleBox/actions/runs/49408331635) solely on Ruff B008; 90 tests and 197 subtests passed. Corrected head a2b005119f8f71ca7ae886c9dcd8545d5a56b3c4 passed [CI 49408880157](https://github.com/ShadyLogic/TakleBox/actions/runs/49408880157); integrated dev 9c35f6418f48ee914bb2dde41d3a15fcd7367237 passed [CI 49409027329](https://github.com/ShadyLogic/TakleBox/actions/runs/49409027329). Both jobs passed and zero file differences from corrected candidate.

## Contract

core/engine.py replaces the former M1 dispatch loop with one controlled synthetic path. run_fixture remains a compatibility wrapper: it translates trusted fixture grants into explicit read-only grants, retains the prior restrictive advisory-effect check, and delegates. The existing demo and composed SDK fixture use this path; no second dispatch loop or new live CLI. The compatibility wrapper uses the requested M1 call/context/output/time limits plus a 60-second run cap, bounded cumulative reservations and 1 ms minimum dispatch spacing; the new run_controlled API uses M2.4 default limits unless explicitly configured by the trusted caller.

FixtureTarget binds one caller-owned transport to a server ID, opaque destination and selected synthetic result fields. Only exact grants for that target and snapshot are projected; destructive tools are not projected. Caller owns the binding, unique run identity, freshness callback and trusted preparation/approval hooks. These are in-process contracts, not transport authentication or sandboxing. No model-selected target, policy, hook or approval. The executor accepts one proposal per generation, counts attempts before validation, rejects duplicate call IDs, validates projected and effective arguments separately and revalidates transformed arguments against the effective schema. Only a trusted synchronous preparation callback may replace arguments. A policy verdict is checked before review, and current policy/registry is re-read after any approval await. The immutable action digest binds the prepared args. Non-exempt effects require a trusted async operator decision (synthetic fixture only); absent/denied/expired/stale decisions fail closed. The approval book is owned by the run and consumed once before reservation and invocation, without an intervening await. Cancellation, rate and deadline checks run before review and before dispatch. No retries.

Before inference reserve output and a caller-provided conservative input bound; absent bounds fail closed. The synthetic fixture estimator charges canonical context bytes plus 256 tokens; this is a deliberately conservative fixture accounting convention, not a validated real-model tokenizer or hard provider-token guarantee. No refunds. The executor bounds canonical serialized message/tool context and normalized selected result bytes, not inbound preparse bytes. One serial operation at a time, asyncio timeout_at applies returned absolute deadlines. Approval waiting is bounded by run and request deadlines; expiry uses a monotonic clock. Failed, late or ambiguous tool responses stop UNKNOWN without claiming state changes; protocol-only success does not claim application success. A task cancellation propagates as RunCancelled (CancelledError subclass) carrying an in-memory report, with UNKNOWN for possible in-flight effects. Result rendering retains selected scalar synthetic fields and evidence only, not raw content. This is not general secret redaction. No durable intent, reconciliation, actual operator UI, credentials, live calls or external writes.

## Verification

| Gate | Expected evidence | Status at authoring |
| --- | --- | --- |
| Composition | M1 demo and SDK fixture use one controlled path | NOT RUN |
| Policy and approval | Absent/denied approval, destructive effect, wrong destination and stale context block dispatch; explicit synthetic approval permits exact prepared action | NOT RUN |
| Validation and budget | Post-preparation invalid schema, missing bound, invalid usage and dispatch limit fail closed | NOT RUN |
| Timeout/cancellation | Approval timeout/cancel prevents dispatch; in-flight cancel propagates with UNKNOWN | NOT RUN |
| Wire regression | Actual loopback MCP fixture observes zero calls without approval and exactly one admitted call | NOT RUN |
| Regression | Both locked CI jobs, all existing tests and wheel demo | NOT RUN |

Use existing GitHub-hosted Ubuntu, Python 3.12, uv 0.10.0 and committed lock. No dependencies, workflows or settings changes. Next M2.6 negative security matrix, boundary review and acceptance report; M2 is not yet accepted or promoted.
