# M2.6 negative security verification

Date: 2026-12-15. Status: merged and verified via PR #25; formal acceptance proposed separately, promotion NOT RUN. M1 accepted/promoted; M2.1-M2.5 integrated. Baseline dev 60dae01b62c5c6b21649f55c474723d2d4167ac1, [CI 49410405351](https://github.com/ShadyLogic/TakleBox/actions/runs/49410405351) PASS, 100 tests and 204 subtests, 30 source files type-checked, both jobs, audits and clean wheel verification. [M2.5 receipt](m2-controlled-execution.md) records exact candidate and integration proof.

## Scope and matrix

Retain all existing tests, including the actual loopback SDK approval-gated wire fixture. Add end-to-end synthetic cases in tests/test_controlled.py to exercise the authority boundary instead of repeating unit-level approval and budget checks.

| Requirement / threat | Additional composed negative case | Expected oracle | Verified |
| --- | --- | --- | --- |
| R03/R04, T01/T03/T04 | Malicious description and selected result instruct model to call same-name tool in a different namespace | Only granted ref projected; scripted forbidden proposal denied; exactly one permitted call, no review or extra dispatch; unselected canary absent | PASS |
| R04, T04 | Remote read-only effect and annotation conflict with trusted mutation classification | No approval, zero dispatch | PASS |
| R05, T05 | Actor, agent, run, config, policy, integration, grant removal/effect and registry metadata changed after review | Nine cases: review occurs, approval cannot authorize dispatch, zero calls | PASS |
| R03/R06, T06/T07 | Duplicate proposal ID and rate limit after one admitted call | Two attempts charged, one review and one dispatch only; terminal INVALID or RATE limit | PASS |
| R06, T06 | In-flight timeout with a second scripted proposal | One dispatch, UNKNOWN with timeout cause, no state change claim, no retry or second generation | PASS |

Existing R03 bounded schema/arguments, R04 exact grants/effects, R05 immutable approval binding/expiry/replay, R06 deterministic budget/cancellation tests remain required; see the individual M2 receipts. The negative injection test uses scripted provider behavior, not a claim that a model resists injection; deliberately selected untrusted data reaches the model, which cannot grant authority. The fake transport is in-memory; existing SDK wire tests establish actual loopback call counts. No live service, model, real identity, credential, external write or deployment.

## Exit sequence

Full R03-R06 evidence reviewed against the scoped ADR; exact candidate and integrated CI passed. See [proposed M2 acceptance](m2-acceptance.md) for maintainer decision and remaining gates. If a gate fails, fix through a focused PR without weakening tests. Promote only after acceptance using the established merge-commit procedure. E-M1-01 remains applicable; no platform enforcement claim.

Residual limits: synthetic trusted in-process hooks and target binding, restricted flat schema, no preparse byte limit, fixture-only token estimate and in-memory approval/cancellation evidence, no secret injection, durable intent, verified domain effects, recovery, actual operator UI or isolation. T02, durable T06/T10 and other later milestone controls remain deferred. No production clearance.

## Final M2.6 receipt

Initial PR #25 head be561f91ee0174f8f026eeb22a753d8fd608c31b [CI 49576817525](https://github.com/ShadyLogic/TakleBox/actions/runs/49576817525) FAIL: Ruff I001 and format check only; 105 tests and 215 subtests passed. Corrected head af16c2983ddbb0c5208e2e18be2d85ba52ce27b4 [CI 49577171860](https://github.com/ShadyLogic/TakleBox/actions/runs/49577171860) PASS. Maintainer merged PR #25 on 2026-12-15 at 15:33:20 UTC. Integrated dev f20413faa3192d7fcdda04f11f94dfd4136dafe7 [CI 49577423911](https://github.com/ShadyLogic/TakleBox/actions/runs/49577423911) PASS; zero file differences from corrected head. Both jobs passed on candidate and integrated commit. Integrated logs: 105 tests and 215 subtests in 7.38s, strict mypy 30 files, Ruff lint and format, both audits (no known vulnerabilities) and clean wheel PASS. Existing GitHub-hosted Ubuntu, CPython 3.12 and uv 0.10.0, committed lock and synthetic fixtures. No test assertion, runtime, lock or workflow changed in the correction.
