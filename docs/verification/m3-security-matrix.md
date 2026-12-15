# M3.6 negative security and durability verification

Date: 2026-12-15. Status: merged and verified via PR #41; R07-R09 scoped verification PASS. Formal acceptance and promotion PASS; see [final M3 receipt](m3-acceptance.md).

Baseline c2b173234dca06cdd38bd193b098e9cf8d33d3b5, [CI 49612974443](https://github.com/ShadyLogic/TakleBox/actions/runs/49612974443) PASS both jobs; 169 tests/330 subtests, strict mypy 44 files, Ruff, both audits, clean wheel. See [ADR 0004](../decisions/0004-credentials-state.md) and [M3.5b receipt](m3-reconciliation.md).

## Matrix

| Requirement / threat | Prior verified evidence | Additional composed gate | Status |
| --- | --- | --- | --- |
| R07/T02/T05 | [References](m3-references.md), [store](m3-secret-store.md), [approval](m3-reference-approval.md), [managed dispatch](m3-managed-executor.md) | Reopen database with absent secret store and same-value replacement reference; neither exposes managed tool or allows send. Rotate during actual resolution; final check denies send. | PASS |
| R07/T02/T01 | [Capture](m3-capture.md), [application executor](m3-application-capture.md) | Raw and Base64 echo denied in composed capture, no credential stored; scan known synthetic values and encodings in schemas, model messages and arguments, reviews, report including final_text, state repr, SQL traces, stdout/stderr and emitted log records, persisted DB and sampled real rollback journals. | PASS |
| R07/R09/T02/T06 | [Managed dispatch](m3-managed-executor.md), [application executor](m3-application-capture.md) | Resolver exception containing synthetic value yields local refusal without send; transport exception containing value yields UNKNOWN without retry; capture commit failure preserves orphan/pending without model publication. Scan applicable public surfaces. | PASS |
| R08/T10 | [State contracts](m3-state-contracts.md), [SQLite](m3-sqlite-state.md), [durable executor](m3-durable-executor.md), [application executor](m3-application-capture.md) | Existing typed atomic intent/terminal/fact/reference, rollback, correlation and no-effect tests remain mandatory. | PASS |
| R09/T06/T10 | [Recovery](m3-pending-recovery.md), [reconciliation](m3-reconciliation.md) | Existing process exit, UNKNOWN block, exact review, migration, corruption, stale/replay, rollback and subsequent independent run tests remain mandatory. | PASS |
| R03-R06/R20 | [M2 acceptance](m2-acceptance.md) | Existing policy, approvals, budgets, SDK wire fixture, locked wheel, strict types, lint/format and audits remain mandatory. | PASS |

Tests use synthetic per-test generated values; trusted transport and store necessarily receive raw values but are not public scan targets. No raw transcript or credential-bearing evidence committed. Canary scans are bounded regression evidence, not proof of universal redaction, arbitrary transformations, secure erasure or protection from dishonest trusted code. Journal sampling observes existing rollback journal bytes during SQL trace callbacks; tests require actual samples on successful capture/use. No live service, credential, deployment or host migration.

## Scope and exit

R07 limited to scoped synthetic stores and selected known-value suppression; production vault, key management, credential lifecycle and transport isolation remain deferred. R08 M3 subset is durable sanitized dispatch intent, approval identity/binding, terminal outcomes and atomic verified state; full attempt/approval event ledger, query/replay, context and retention are M4 scope. R09 limited to serial recovery and trusted reviewed recorded evidence, with no new credential authority through reconciliation; live read-only evidence acquisition and production recovery deferred. No exactly-once, power-loss, tamper-proof, authenticated reviewer or concurrent ownership guarantee. Existing E-M1-01 procedural exception applies. No claim of production readiness.

Local pinned Ruff and locked execution unavailable; static review only. Exact hosted candidate and integrated CI required. After verification, prepare separate M3 scoped acceptance report for maintainer approval; only then promote identical accepted dev to main via reviewed merge commit.

## Final M3.6 receipt

PR #41 head 2dfa0b8b0051870912d89217193a2c778f38766f [CI 49613750813](https://github.com/ShadyLogic/TakleBox/actions/runs/49613750813) PASS; integrated dev 00b2ccb35383eb7856b2119a8fc8afdba6c0e603 [CI 49613943124](https://github.com/ShadyLogic/TakleBox/actions/runs/49613943124) PASS. Both jobs, zero file differences, 173 tests/332 subtests in 12.48s, strict mypy 44 files, Ruff lint/format, both audits and clean wheel PASS. Actual rollback journal samples required by successful capture/use test. Test/docs-only increment. See [M3 acceptance and promotion receipt](m3-acceptance.md).
