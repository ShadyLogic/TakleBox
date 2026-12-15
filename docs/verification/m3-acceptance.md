# M3 acceptance report

Date: 2026-12-15. Disposition: ACCEPTED AND PROMOTED within the synthetic scope of [ADR 0004](../decisions/0004-credentials-state.md). All implementation, acceptance and promotion checks verified; missing dev ref restored at the exact accepted commit. M4 NOT RUN. No authorization for real credentials, live services or deployment.

## Candidate and environment

Implementation baseline dev 00b2ccb35383eb7856b2119a8fc8afdba6c0e603, identical files to PR #41 head 2dfa0b8b0051870912d89217193a2c778f38766f. [Candidate CI 49613750813](https://github.com/ShadyLogic/TakleBox/actions/runs/49613750813) and [integrated CI 49613943124](https://github.com/ShadyLogic/TakleBox/actions/runs/49613943124): both sdk-spike and package-checks PASS. GitHub-hosted Ubuntu, CPython 3.12.16, uv 0.10.0, committed project lock and existing CI workflow. Synthetic scripted providers, in-memory credential store, temporary SQLite databases, mock HTTP and loopback MCP SDK fixtures. Integrated logs: 173 tests and 332 subtests in 12.48s, strict mypy 44 files, Ruff lint/format, both dependency audits (no known vulnerabilities), locked install and clean wheel verification PASS. No independent local execution claimed. No GPU, BLOCBIRD, external service or live model required or validated.

## Acceptance matrix

| Gate | Disposition | Evidence and scope |
| --- | --- | --- |
| R07 scoped references and managed projection | PASS within M3 | Exact agent/server/tool/schema/destination/field/version binding, hide managed fields, reject model override, committed/current reference gate; v1 secret-free action digest compatibility |
| R07 approval and resolution | PASS within M3 | v2 reference-bearing digest, immutable single-use approval, post-review and post-resolution checks, validated complete wire schema, zero dispatch on missing/stale binding or failed resolution |
| R07 verified capture and suppression | PASS within M3 | Reviewed application classification, selected typed extraction, scoped store, no publication before verified durable state commit; known-value raw/encoded echo denial and fixed diagnostic containment; orphan reference grants no authority |
| R08 durable intent and verified state | PASS for M3 subset | Sanitized intent includes exact action binding and approval identity when required; durable intent precedes dispatch; atomic terminal and typed fact/reference delta, expected-version and provenance checks; protocol success is not application success |
| R08 complete event ledger | NOT RUN (M4) | Full attempts/refusals/approval event history, event querying, replay, reporting, context and restore remain M4, not claimed complete here |
| R09 recovery | PASS within M3 | Pending becomes UNKNOWN on trusted serial new-run entry; original context/history preserved, affected scope blocked, no automatic mutation retry; abrupt subprocess exit at committed intent/synthetic send/terminal boundaries |
| R09 reconciliation | PASS within M3 | Explicit trusted reviewed recorded application evidence, exact action/digest/scope/version, unique evidence ID, separate linked record preserves UNKNOWN; verified facts-only state update and no-effect rejection; rollback/replay/corruption denial |
| R09 restart credential loss | PASS within M3 | Missing store and same-value replacement reference cannot expose or authorize managed tool after reopen; no automatic credential recapture or fallback |
| T02/T05/T06/T10 negative matrix | PASS within M3 | [M3.6](m3-security-matrix.md): bounded synthetic canary scans of public messages, schemas, reports, diagnostics/logs, SQL traces, DB artifacts and actual rollback journal samples; resolution rotation and secret-bearing backend errors, prior atomicity and recovery tests |
| R03-R06/R20 regression | PASS within M3 | Single controlled executor; previous SDK/policy/approval/budget regression and locked environment checks retained; English documentation, reproducible evidence |
| Platform-enforced integration checks | BLOCKED | Existing approved E-M1-01 procedural exception, not platform enforcement |
| Maintainer M3 acceptance | PASS | PR #42 merged by maintainer after both CI jobs passed |
| Accepted dev and main promotion | PASS | Exact integrated and main-target CI, merge commit, exact main push, identical tree; missing dev restored and verified |

## Evidence trail

| Increment / PR | Integrated dev SHA | Integrated CI |
| --- | --- | --- |
| M3.1 #30 | 7e339b032cd6d888e018a2da93d06752af4730f6 | [49583651197](https://github.com/ShadyLogic/TakleBox/actions/runs/49583651197) |
| M3.2a #31 | 9dd15dc4ed9b251a52d6e756cbb63138a864c435 | [49584886225](https://github.com/ShadyLogic/TakleBox/actions/runs/49584886225) |
| M3.2b #32 | 57e9285442479625c583214f62c53c6a80be9158 | [49586915802](https://github.com/ShadyLogic/TakleBox/actions/runs/49586915802) |
| M3.2c #33 | 8cb64a54097d769d97fcc9064ad225e2115e3d7f | [49587889793](https://github.com/ShadyLogic/TakleBox/actions/runs/49587889793) |
| M3.3a #34 | bc89233fc776fd4a48c939dbeccfbd6595601cec | [49588745765](https://github.com/ShadyLogic/TakleBox/actions/runs/49588745765) |
| M3.3b #35 | d3e79f89ae4993f32d171a7b8ef79994cd0f7821 | [49594646019](https://github.com/ShadyLogic/TakleBox/actions/runs/49594646019) |
| M3.4a #36 | 90e5eca72049e9724a4603dde1e61404eb63e761 | [49597109547](https://github.com/ShadyLogic/TakleBox/actions/runs/49597109547) |
| M3.4b #37 | 3ef3f9824bd0a272682bf6e87ece48102903bb0e | [49598106129](https://github.com/ShadyLogic/TakleBox/actions/runs/49598106129) |
| M3.4c #38 | cb31f92b088db2da34e662ee0f7adbe843b8cd99 | [49600537771](https://github.com/ShadyLogic/TakleBox/actions/runs/49600537771) |
| M3.5a #39 | 1e128e43fb23a7520633da59a832a1416d28917f | [49610708711](https://github.com/ShadyLogic/TakleBox/actions/runs/49610708711) |
| M3.5b #40 | c2b173234dca06cdd38bd193b098e9cf8d33d3b5 | [49612974443](https://github.com/ShadyLogic/TakleBox/actions/runs/49612974443) |
| M3.6 #41 | 00b2ccb35383eb7856b2119a8fc8afdba6c0e603 | [49613943124](https://github.com/ShadyLogic/TakleBox/actions/runs/49613943124) |

All listed integrated runs PASS per reviewed receipts. Individual exact candidate evidence and corrections: [references](m3-references.md), [store](m3-secret-store.md), [reference approvals](m3-reference-approval.md), [capture](m3-capture.md), [state contracts](m3-state-contracts.md), [SQLite](m3-sqlite-state.md), [durable executor](m3-durable-executor.md), [managed executor](m3-managed-executor.md), [application capture](m3-application-capture.md), [pending recovery](m3-pending-recovery.md), [reconciliation](m3-reconciliation.md), [security matrix](m3-security-matrix.md). Earlier Ruff/type failures were corrected and exact subsequent candidates verified; failed runs are not counted as passes. Commands and fixtures: committed .github/workflows/m0-compatibility.yml, uv lock --check, locked sync, pip check, Ruff, mypy, pytest in unprivileged loopback-only namespace, SDK probe, hash-export pip-audit and locked backend build/clean wheel.

## Residual limitations and deferred controls

- Secret storage is synthetic and in-memory only; production vault, encryption/key management, lifecycle/revocation workflows, secure erasure and restart persistence are not verified. Missing or stale reference fails closed; authorized recapture requires a separately reviewed integration path.
- Trusted local code, identities, classifier, reviewer and serial ownership are assumed. No malicious-plugin isolation, authenticated reviewer service, concurrent rotation guarantees, universal redaction or arbitrary encoded/covert-channel detection. No live transport with real credentials tested. Known-value canary scans are bounded evidence.
- SQLite schema v2 uses DELETE rollback journal, FULL synchronization, foreign keys, bounded typed records and transactions. Exact v1-to-v2 migration verified in temporary fixture, not on host data. Back up before migration; v1 binaries reject v2. No arbitrary power-loss, tamper-proof or exactly-once remote execution guarantee. Full backup/restore/replay and event reporting remain M4.
- R08 full event ledger, R09 live read-only evidence acquisition, context/replay/reporting (R08-R11), actual service integration M5/M6, persistent memory, isolation, concurrency and scheduling remain future gates. Existing M2 schema subset and fixture accounting limitations remain. No production clearance.

## Continuing exception E-M1-01

Private GitHub Free repository lacks rulesets per maintainer; platform enforcement remains BLOCKED. [Approved E-M1-01](m1-acceptance.md) substitutes reviewed exact-candidate PRs, both CI jobs, integrated push verification, no direct/force pushes, dev preservation and reviewed merge-commit promotion. A writer can bypass these procedures. Owner: maintainer with contributor assistance; revisit before production or if account/access/governance changes. No settings, visibility or billing change proposed. No new exception requested for the synthetic ADR 0004 scope; M4 portions of shared requirements remain explicitly NOT RUN.

## Final acceptance, promotion and branch recovery receipt

- PR #42 accepted by maintainer merge at 2026-12-15 18:31:50 UTC. Exact candidate 23812dbdf55297625f0d6713d95874d3fb56f090, [CI 49615414305](https://github.com/ShadyLogic/TakleBox/actions/runs/49615414305) PASS both jobs. Accepted dev 2bcdee6cefd57169f5db03bba1a3973001042cd0, [push CI 49615993117](https://github.com/ShadyLogic/TakleBox/actions/runs/49615993117) PASS both jobs; candidate/integrated compare has zero changed files.
- PR #43 main-target merge candidate 52871a56d2a8fcd935ec6c9cb07c440868d45cce, zero file differences from accepted dev, [CI 49616568341](https://github.com/ShadyLogic/TakleBox/actions/runs/49616568341) PASS both jobs. Merged 2026-12-15 18:35:51 UTC; promoted main 7fa9b57ceafbf1c26152f5bc5a6725da1eb606b5, parents former main b6fa521c286272645870a30289d4d61862ac0331 and exact accepted dev. [Main push CI 49616821957](https://github.com/ShadyLogic/TakleBox/actions/runs/49616821957) PASS both jobs; handoff reports 173 tests/332 subtests, strict mypy 44 files, Ruff, both audits and clean wheel. Accepted dev is the merge base, main ahead four/behind zero, zero changed files; both commits share exact Git tree 6a1ee0d803bf18058c71fe0e1647c2297cdf277a.
- Branch incident: after PR #43, dev no longer resolved. On 2026-12-15 resume, complete branch listing omitted dev and direct branch lookup returned 404 Branch not found. Repository metadata independently reported delete_branch_on_merge=false. Cause unknown; do not attribute to automatic deletion or a specific actor without evidence. Earlier M0 incident recorded in CONTRIBUTING.md. No lost accepted content established.
- Recovery: maintainer explicitly authorized create-only restoration if absent. Recreated dev at exact accepted SHA 2bcdee6cefd57169f5db03bba1a3973001042cd0, not the main merge commit. Readback verified dev at that SHA and main unchanged at 7fa9b57ceafbf1c26152f5bc5a6725da1eb606b5. No overwrite, force push, deletion or settings change. Branch preservation restored. Fresh restoration push [CI 49617886202](https://github.com/ShadyLogic/TakleBox/actions/runs/49617886202) PASS both jobs (rechecked after restoration); exact-dev acceptance and restoration CI both PASS. Require closure PR checks green before merging this receipt; verify integrated closure push before M4.
- E-M1-01 remains applicable, platform enforcement BLOCKED. No new exception or live authorization. Main retains accepted M3 snapshot; closure documents advance through dev only, not a standalone main promotion. M4 design and implementation NOT RUN at receipt authoring.

## Integrated closure receipt

PR #44 head aac5b00ad27c56fb59a9679aa25607547ba291ac, [PR CI 49618344520](https://github.com/ShadyLogic/TakleBox/actions/runs/49618344520) PASS both jobs. Merged 2026-12-15 18:45:03 UTC; integrated dev 2fce72e23a405ae685e752d352b03617cfc29ed4, [push CI 49618711678](https://github.com/ShadyLogic/TakleBox/actions/runs/49618711678) PASS both jobs. Zero candidate/integrated file differences. Main unchanged at 7fa9b57ceafbf1c26152f5bc5a6725da1eb606b5; dev preserved. M3 closure complete; M4 design review may proceed. No standalone documentation promotion.
