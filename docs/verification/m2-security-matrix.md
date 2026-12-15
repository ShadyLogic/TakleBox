# M2.6 negative security verification

Date: 2026-12-15. Status: candidate security regression increment. Formal acceptance and promotion NOT RUN. M1 accepted/promoted; M2.1-M2.5 integrated. Baseline dev 60dae01b62c5c6b21649f55c474723d2d4167ac1, [CI 49410405351](https://github.com/ShadyLogic/TakleBox/actions/runs/49410405351) PASS, 100 tests and 204 subtests, 30 source files type-checked, both jobs, audits and clean wheel verification. [M2.5 receipt](m2-controlled-execution.md) records exact candidate and integration proof.

## Scope and matrix

Retain all existing tests, including the actual loopback SDK approval-gated wire fixture. Add end-to-end synthetic cases in tests/test_controlled.py to exercise the authority boundary instead of repeating unit-level approval and budget checks.

| Requirement / threat | Additional composed negative case | Expected oracle | Candidate |
| --- | --- | --- | --- |
| R03/R04, T01/T03/T04 | Malicious description and selected result instruct model to call same-name tool in a different namespace | Only granted ref projected; scripted forbidden proposal denied; exactly one permitted call, no review or extra dispatch; unselected canary absent | NOT RUN |
| R04, T04 | Remote read-only effect and annotation conflict with trusted mutation classification | No approval, zero dispatch | NOT RUN |
| R05, T05 | Actor, agent, run, config, policy, integration, grant removal/effect and registry metadata changed after review | Nine cases: review occurs, approval cannot authorize dispatch, zero calls | NOT RUN |
| R03/R06, T06/T07 | Duplicate proposal ID and rate limit after one admitted call | Two attempts charged, one review and one dispatch only; terminal INVALID or RATE limit | NOT RUN |
| R06, T06 | In-flight timeout with a second scripted proposal | One dispatch, UNKNOWN with timeout cause, no state change claim, no retry or second generation | NOT RUN |

Existing R03 bounded schema/arguments, R04 exact grants/effects, R05 immutable approval binding/expiry/replay, R06 deterministic budget/cancellation tests remain required; see the individual M2 receipts. The negative injection test uses scripted provider behavior, not a claim that a model resists injection; deliberately selected untrusted data reaches the model, which cannot grant authority. The fake transport is in-memory; existing SDK wire tests establish actual loopback call counts. No live service, model, real identity, credential, external write or deployment.

## Exit sequence

Review full R03-R06 matrix, inspect exact candidate and integrated CI, then propose formal M2 acceptance separately with actual SHA/run evidence and maintainer decision. If a gate fails, fix through a focused PR without weakening tests. Promote only after acceptance using the established merge-commit procedure. E-M1-01 remains applicable; no platform enforcement claim.

Residual limits: synthetic trusted in-process hooks and target binding, restricted flat schema, no preparse byte limit, fixture-only token estimate and in-memory approval/cancellation evidence, no secret injection, durable intent, verified domain effects, recovery, actual operator UI or isolation. T02, durable T06/T10 and other later milestone controls remain deferred. No production clearance.
