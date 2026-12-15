# M2.3 single-use approval binding

Status: merged and verified via PR #22. R05 partial implementation; exact candidate and integration CI PASS.

Baseline PR #21 head 7b2c976f07c9acf90af452ae96847b3584872cc0 passed [CI 49406994233](https://github.com/ShadyLogic/TakleBox/actions/runs/49406994233); integrated dev f460edee588d8f0064f83c266e4ac3d01aa50066 passed [CI 49407140777](https://github.com/ShadyLogic/TakleBox/actions/runs/49407140777). Both jobs passed; zero file differences.

## Contract

core/approval.py defines a frozen ApprovalRecord, explicit OperatorDecision, ApprovalCheck and a bounded in-memory ApprovalBook owned by one trusted serial executor for one run and designated approver. A record binds the exact EffectiveAction digest (including scope, tool/schema, destination, args, effects, policy and version identities and reserved empty secret binding), run, action/call IDs, approver, explicit decision and monotonic issuance/expiry. Records are evidence, not bearer tokens; consume takes the action and current policy/registry, never an external approval record or digest as authority. Model output and remote data cannot issue approval. Only trusted caller code may record an actual operator decision for the reviewed action; identity authentication and presentation of sanitized effective actions remain integration responsibilities.

An approval can be recorded only when current policy requires it. Denial or exempt reads cannot be overridden via the approval book. Missing records, mismatched bindings, denied decisions, stale current policy or snapshot, expiry, cancellation and invalid clocks never return APPROVED. Consuming a found record burns it before checks; failure cannot be retried using that record. Duplicate action or call IDs cannot be reissued in the book, even after consumption. A different book has no authority from this book's records. Default and maximum capacity 1024 records; consumed records count toward the limit. TTL must be positive and at most 300 seconds, with exclusive expiry. Injected monotonic clock enables deterministic tests; backwards, nonfinite or failed clock invalidates the book. No persistence, cross-process validity, concurrency guarantees, token export, real credentials or transport calls.

M2.5 must own the book and current context, obtain the actual trusted operator decision, enforce cancellation and run budget/deadline, recheck current policy and destination, consume immediately before one dispatch without an intervening await, and stop on failure. APPROVED alone is not proof of dispatch or success. No changes to the M1 fixture execution path.

## Verification

| Gate | Expected evidence | Status |
| --- | --- | --- |
| Binding | Same canonical action succeeds once; changes to arguments, target, IDs, effects and versions deny | PASS |
| Replay and denial | Missing/foreign records, repeated use, duplicate IDs, denied/cancelled decisions | PASS |
| Freshness | Policy, registry and state changes deny; destructive and exempt read approvals rejected | PASS |
| Expiry and limits | Exact expiry boundary, backwards/nonfinite clock, invalid TTL, bounded records | PASS |
| Regression | Both locked CI jobs; existing synthetic fixture behavior unchanged | PASS |

Final receipt: PR #22 head 0ffb01abdb5823654be50eaec656ce7ca6813a9d [CI 49407579202](https://github.com/ShadyLogic/TakleBox/actions/runs/49407579202) PASS; integrated dev 66558e45607204ffbec9c6b06896ab49b010d262 [CI 49407727462](https://github.com/ShadyLogic/TakleBox/actions/runs/49407727462) PASS. Both jobs completed successfully; zero file differences. Existing GitHub-hosted Ubuntu, Python 3.12, uv 0.10.0 and committed lock. No dependency or workflow changes. M2.4 adds cumulative execution budgets, rate limits, deadlines and cancellation; M2.5 integrates authorization and approval into the single synthetic execution path. Durable intent/state and credentials remain later milestones.
