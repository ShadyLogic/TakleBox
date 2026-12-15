# M2 acceptance report

Date: 2026-12-15. Disposition: ACCEPTED AND PROMOTED on 2026-12-15. Implementation, acceptance and promotion evidence PASS within the synthetic scope of [ADR 0003](../decisions/0003-controlled-execution.md). M3 NOT RUN. This is not authorization for live execution or deployment.

## Candidate and environment

Implementation baseline dev f20413faa3192d7fcdda04f11f94dfd4136dafe7, identical files to PR #25 final head af16c2983ddbb0c5208e2e18be2d85ba52ce27b4. [Candidate CI 49577171860](https://github.com/ShadyLogic/TakleBox/actions/runs/49577171860) and [integrated CI 49577423911](https://github.com/ShadyLogic/TakleBox/actions/runs/49577423911) both jobs PASS. GitHub-hosted Ubuntu, CPython 3.12, uv 0.10.0, committed project lock and versioned fixtures/workflow. Synthetic scripted providers, mock HTTP and actual loopback MCP SDK fixtures; no live model, service, credentials, GPU or BLOCBIRD execution required or claimed. No dependency or workflow changes across M2.

## Acceptance matrix

| Gate | Status | Evidence and scope |
| --- | --- | --- |
| R03 projected/effective validation | PASS within M2 | M2.1 shared bounded flat primitive schema, separate final validation after trusted preparation, unsupported constraints and malformed/extra/wrong-type arguments denied without dispatch |
| R04 default-deny trusted policy | PASS within M2 | M2.2 exact server/tool/schema/destination grants; independently classified effect; explicit read exemption only; permitted mutations/public/unknown effects require review; destructive dispatch categorically denied in M2 |
| R05 immutable approval and reauthorization | PASS within M2 | M2.2/M2.3/M2.5 canonical effective action binding, context and policy freshness, one-time consumption, expiry, replay rejection, cancellation; empty reserved versioned secret-reference binding only, actual references/values deferred to M3 |
| R06 execution limits | PASS within M2 | M2.4/M2.5 cumulative reservations, attempt/error/inference limits, time/rate/context/result limits, sticky cancellation and UNKNOWN/no retry; fixture-only input accounting, not a proven real-model token bound |
| Single dispatch pipeline and M1 compatibility | PASS | M2.5 compatibility wrapper delegates to controlled path; actual loopback fixture verifies zero unapproved and one approved call; offline demo and existing transport tests retained |
| Negative security verification | PASS within M2 | M2.6 malicious selected data and metadata, cross-server denial, advisory effect spoofing, nine stale review variants, duplicate/rate termination, in-flight timeout UNKNOWN/no retry |
| R20 regression and locked installation | PASS within scope | Both existing jobs, 105 tests/215 subtests, strict mypy 30 files, Ruff lint and formatting, both audits with no known vulnerabilities, clean wheel verification |
| Platform-enforced integration checks | BLOCKED | E-M1-01 previously approved; procedural controls continue, not technical enforcement |
| Maintainer M2 acceptance | PASS | PR #26 merged after both exact candidate jobs passed; see final receipt |
| Acceptance integrated dev push and promotion | PASS | Exact integration and main-target PR CI, maintainer merge commit, exact main push, unchanged dev verification; see final receipt |

## Evidence trail

| Increment / PR | Integrated dev SHA | Integrated CI run |
| --- | --- | --- |
| Design #19 | 3459ac895ee5885dc3b34be39af1836da18d32db | [49405726980](https://github.com/ShadyLogic/TakleBox/actions/runs/49405726980) |
| M2.1 #20 | 0f927a08a482ddb2174b36c76b8c9de1e0b1bd9e | [49406422171](https://github.com/ShadyLogic/TakleBox/actions/runs/49406422171) |
| M2.2 #21 | f460edee588d8f0064f83c266e4ac3d01aa50066 | [49407140777](https://github.com/ShadyLogic/TakleBox/actions/runs/49407140777) |
| M2.3 #22 | 66558e45607204ffbec9c6b06896ab49b010d262 | [49407727462](https://github.com/ShadyLogic/TakleBox/actions/runs/49407727462) |
| M2.4 #23 | 9c35f6418f48ee914bb2dde41d3a15fcd7367237 | [49409027329](https://github.com/ShadyLogic/TakleBox/actions/runs/49409027329) |
| M2.5 #24 | 60dae01b62c5c6b21649f55c474723d2d4167ac1 | [49410405351](https://github.com/ShadyLogic/TakleBox/actions/runs/49410405351) |
| M2.6 #25 | f20413faa3192d7fcdda04f11f94dfd4136dafe7 | [49577423911](https://github.com/ShadyLogic/TakleBox/actions/runs/49577423911) |

All listed integrated runs PASS per individual receipts. See [validation](m2-validation.md), [policy](m2-policy.md), [approval](m2-approval.md), [budget](m2-budget.md), [composition](m2-controlled-execution.md), and [security matrix](m2-security-matrix.md) for exact candidate runs, failures and corrections. PR #23 initially failed Ruff B008; PR #25 initially failed I001 and format. Both corrected without weakening tests. Final integrated package tests took 7.38s. Commands and fixtures: committed .github/workflows/m0-compatibility.yml, uv lock --check, locked sync, pip check, Ruff, mypy, pytest in unprivileged loopback-only namespace, SDK probe, hash-export pip-audit and locked backend build/clean wheel. No local independent execution claimed; CI logs and repository receipts are the evidence.

## Residual limitations and deferred controls

- R03: restricted flat primitive schema dialect, canonical byte caps after JsonObject parsing, not comprehensive inbound preparse limits. Unsupported schemas fail closed.
- R04/R05: caller-owned trusted in-process target, identity, preparation, freshness and approval hooks; no authenticated operator interface, actual secret references or credential handling, general configuration-to-execution path or plugin sandbox. Approvals are run-local, not durable. Destructive dispatch remains disabled.
- R06: conservative fixture accounting, normalized result/context bytes and timeout/cancellation tests do not establish hard real-model token guarantees, hostile-provider enforcement, remote rollback or production isolation.
- T01/T03/T04/T05/T06/T07: tests establish scoped synthetic runtime authority and denial, not model injection resistance, universal exfiltration prevention, cross-agent isolation, durable intent, verified application effects or exactly-once semantics. Selected scalar result rendering is not comprehensive redaction.
- T02 and durable T06/T10, R07-R09 credentials/state/reconciliation M3, R08-R11 ledger/context/replay M4, actual service integration M5/M6, memory/isolation/concurrency/scheduling and provider expansion remain later gates. No live writes, deployment or production security clearance.

## Continuing exception E-M1-01

The private GitHub Free repository has no rulesets per maintainer. Platform enforcement remains BLOCKED. [Previously approved exception](m1-acceptance.md) substitutes exact-candidate reviewed PRs and both CI jobs, integrated push checks, no direct/force pushes, dev preservation and reviewed merge-commit promotion. Anyone with sufficient write access can bypass these procedures. Owner: maintainer with contributor assistance. Revisit if plan, access, deployment exposure or governance changes and before production deployment. No settings, visibility or billing changes proposed. No new exception proposed for the scoped synthetic implementation.

## Final acceptance and promotion receipt (2026-12-15)

Maintainer accepted scoped M2 by merging PR #26 at 15:37:58 UTC and promoted it via PR #27 at 15:41:13 UTC. E-M1-01 continues; platform enforcement remains BLOCKED. No repository settings changed.

| Stage | Exact head / integrated SHA | CI run | Status |
| --- | --- | --- | --- |
| Acceptance PR #26 | 36d351259c349863187e3af4c1f4ac24ae282a0f | [49578182224](https://github.com/ShadyLogic/TakleBox/actions/runs/49578182224) | PASS |
| Accepted dev push | 026924da60206b4472d218e143dc38fda9014b0e | [49578452804](https://github.com/ShadyLogic/TakleBox/actions/runs/49578452804) | PASS |
| Main-target promotion PR #27 | 026924da60206b4472d218e143dc38fda9014b0e | [49578870601](https://github.com/ShadyLogic/TakleBox/actions/runs/49578870601) | PASS |
| Promoted main push | b6fa521c286272645870a30289d4d61862ac0331 | [49579167590](https://github.com/ShadyLogic/TakleBox/actions/runs/49579167590) | PASS |

Both sdk-spike and package-checks succeeded in all four runs. Final main package logs: 105 tests and 215 subtests in 7.60s; Ruff lint/format, strict mypy 30 files, locked install, both dependency audits (no known vulnerabilities) and clean wheel verification PASS. GitHub comparisons returned zero file differences between PR #26 head and accepted dev, between accepted dev and PR #27 merge candidate 5c63c9a536d12b972e300b003a65cc9438084e6e, and between accepted dev and promoted main. Accepted dev is an ancestor of promoted main; dev ref independently verified unchanged. Same locked environment and synthetic fixtures as implementation. No live checks, deployment or M3 implementation. M2 closed within ADR 0003 scope. Record this receipt on dev through a reviewed documentation PR; main retains its verified promotion snapshot until the next approved promotion. Next action is M3 design review. All residual limitations above remain.
