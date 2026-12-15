# M4 acceptance report

Date: 2026-12-15. Disposition: ACCEPTED AND PROMOTED within the synthetic trusted serial fixture scope of [ADR 0005](../decisions/0005-ledger-context-replay.md). Implementation, maintainer acceptance and main promotion verified. M5 implementation NOT RUN. No authorization for real credentials, live services, host migration or deployment.

## Candidate and environment

Implementation baseline dev a92bff1ad0c6e4eb4dc4fe73613c5a635a3f87e2, identical files to PR #61 head 44a7290830be2c16eb5a9502ebde5a561131561d. [Candidate CI 49656486028](https://github.com/ShadyLogic/TakleBox/actions/runs/49656486028) and [integrated CI 49656632857](https://github.com/ShadyLogic/TakleBox/actions/runs/49656632857): both sdk-spike and package-checks PASS. GitHub-hosted Ubuntu, CPython 3.12.16, uv 0.10.0 and committed dependency lock. Integrated job logs: 278 tests and 448 subtests in 10.08s, Ruff lint PASS, 62 files formatted, mypy PASS 62 source files, both dependency audits PASS (no known vulnerabilities reported), locked installation and clean wheel verification PASS. Synthetic scripted providers, temporary SQLite databases, in-memory scoped credentials and isolated loopback SDK fixtures. No independent local locked execution claimed. Main remains 7fa9b57ceafbf1c26152f5bc5a6725da1eb606b5 and dev preserved.

## Acceptance matrix

| Gate | Disposition | Evidence and scope |
| --- | --- | --- |
| R08 / T05 / T10 typed ledger and scope | PASS within M4 | Bounded immutable versioned events, runtime identities, ordered exact-scope query/pagination, lifecycle/source linkage and typed refusal/status evidence; oversized batch count, no invented attempts, pre-ledger coverage disclosed |
| R08 / T05 / T10 atomic evidence and verified state | PASS within M4 | Single SQLite transaction for dispatch intent and event, terminal/classification and delta; approvals, no send on admission/intent failure, no publication before commit, separate invocation observation, protocol not application success |
| R09 / T06 recovery and reviewed reconciliation | PASS within M4 | Crash, cancellation, ambiguous outcomes and failed commit retain pending/UNKNOWN; reviewed reconciliation retains original uncertainty, facts-only delta, affected scope blocked without blind retry; actual restored-runtime tests |
| R10 / T01 / T05 / T07 bounded context | PASS within M4 | Pure deterministic whole-pair packing; mandatory/error/latest retention, allowlisted state provenance, current projected schema, byte and trusted exact-request input bound plus output reserve; cumulative no-refund budget and deadline; stale policy/schema/state denial, multibyte bounds and evicted-ID duplicate refusal |
| R11 / T10 export and replay | PASS within M4 | Canonical versioned bounded checksummed export, read-only exact scope/history, validated links and typed reduction; deterministic report counts and evidence-linked outcomes, pending/UNKNOWN and pre-ledger gaps retained; reject invalid/corrupt evidence |
| R11 / T06 / T10 backup and restore | PASS within M4 | Quiesced bounded v1/v2/v3 backup, manifest and integrity/schema/FK validation, separate fresh destination, exact evidence and report equality; legacy validation on disposable migrated copy, original preserved, migration and publication rollback, missing/replacement credential denial |
| T01/T02/T05/T06/T07/T10 composed negative matrix | PASS within M4 | Prior M2/M3 regressions retained, composed credential/state/approval and context/replay/restore tests; known-value and encoded canary scans of messages, reports, diagnostics, SQL traces, sampled journals, DB, export and backup artifacts |
| R01/R03-R07/R20 regression | PASS within M4 | Same controlled executor and explicit contracts, prior locked synthetic suite and SDK probes retained; no service-specific core path or dependency changes |
| Platform-enforced integration checks | BLOCKED | Existing approved E-M1-01 procedural exception; no claim of technical protection |
| Full public-history exposure audit | NOT RUN | Separate repository exposure risk; not a claim of clean history or a new exception to R08-R11. Track remediation with maintainer before any real credential use or public release |
| Live provider/tool execution, old matching binary, production migration | NOT RUN | Outside synthetic ADR 0005 scope; real Ollama complete-input accounting unsupported for ledger mode; no downgrade or live authorization |
| Maintainer M4 acceptance | PASS | PR #62 maintainer merge, exact candidate and integrated CI PASS, zero file differences |
| Main-target promotion and integrated main | PASS | PR #63 main-target CI and main push CI PASS, merge commit, identical accepted dev tree, dev preserved |

## Evidence trail

ADR 0005 design accepted via PR #45, candidate CI 49619331153 and integrated CI 49619508884 PASS both jobs. Subsequent implementation receipts below were reviewed at the implementation baseline; each documents successful exact candidate and integrated CI, with no candidate/integrated file differences.

| Increment / PR | Integrated dev SHA | Integrated CI |
| --- | --- | --- |
| [M4.1a #46](m4-ledger-records.md) | d49f755624a6761ba36f4bf33a6ca20472a52263 | [49620486226](https://github.com/ShadyLogic/TakleBox/actions/runs/49620486226) |
| [M4.1b #47](m4-ledger-lifecycle.md) | f31578155f107af702f3c7de58d7da821cad978a | [49621922200](https://github.com/ShadyLogic/TakleBox/actions/runs/49621922200) |
| [M4.2a1 #48](m4-sqlite-migration.md) | b74bdea6070ac31e60b44033e0d5d640f2d4907a | [49623718870](https://github.com/ShadyLogic/TakleBox/actions/runs/49623718870) |
| [M4.2a2 #49](m4-ledger-persistence.md) | 0240d120c57244deca51ba695d9768f8e47660f1 | [49626331762](https://github.com/ShadyLogic/TakleBox/actions/runs/49626331762) |
| [M4.2b1 #50](m4-ledger-atomic.md) | 470e47cae5c57559e75cdac0fb8243b7ee642813 | [49627865417](https://github.com/ShadyLogic/TakleBox/actions/runs/49627865417) |
| [M4.2b2 #51](m4-ledger-recovery.md) | b809ecba47773dd6b0dada8d2f1ae41e868ad823 | [49630157937](https://github.com/ShadyLogic/TakleBox/actions/runs/49630157937) |
| [M4.2b3 #52](m4-ledger-executor.md) | 55edb77e9d36b11da1fbd732f0f643b34fdb6518 | [49640093313](https://github.com/ShadyLogic/TakleBox/actions/runs/49640093313) |
| [M4.2c #53](m4-ledger-integration.md) | 8ba77285558f759e49bd32db6b28b70433221489 | [49642537954](https://github.com/ShadyLogic/TakleBox/actions/runs/49642537954) |
| [M4.3a #54](m4-context-packer.md) | c3f9c4415c05861e0d2adf74620324de193e88bd | [49644732098](https://github.com/ShadyLogic/TakleBox/actions/runs/49644732098) |
| [M4.3b #55](m4-input-accounting.md) | bd50a2f55d674b5829b0ba1aa189960d48320668 | [49648244011](https://github.com/ShadyLogic/TakleBox/actions/runs/49648244011) |
| [M4.3c #56](m4-context-executor.md) | f18b9ae98d6bf0aff22af54395072ee072e8a909 | [49649934978](https://github.com/ShadyLogic/TakleBox/actions/runs/49649934978) |
| [M4.4a #57](m4-run-export.md) | a6228b1e4707b3bdc4bd516ade8285367752a0eb | [49650952369](https://github.com/ShadyLogic/TakleBox/actions/runs/49650952369) |
| [M4.4b #58](m4-replay.md) | 64b634b44555adb5cc8152f3d2439b35b659015f | [49652624543](https://github.com/ShadyLogic/TakleBox/actions/runs/49652624543) |
| [M4.5a #59](m4-backup.md) | 44db444ad27527a299633421ffe900b8d228b676 | [49654165076](https://github.com/ShadyLogic/TakleBox/actions/runs/49654165076) |
| [M4.5b #60](m4-restore.md) | 6739af50609490142c5f546fbfa4ed0bba6ae0ee | [49655764732](https://github.com/ShadyLogic/TakleBox/actions/runs/49655764732) |
| [M4.6 #61](m4-security-matrix.md) | a92bff1ad0c6e4eb4dc4fe73613c5a635a3f87e2 | [49656632857](https://github.com/ShadyLogic/TakleBox/actions/runs/49656632857) |

Earlier formatter and type errors were corrected before merge and exact corrected candidates verified. Failed runs do not count as passes. PR #61 passed on first attempt. Commands and fixtures are in the committed CI workflow: reviewed lock check and locked sync, pip check, Ruff lint/format, mypy, pytest in unprivileged loopback-only namespace, SDK probe, locked dependency audits, and clean wheel build/install verification. Current acceptance candidate changes documentation only; fresh CI still required.

## Residual limitations and deferred controls

- Trusted single-owner serial runtime, synthetic credentials, trusted policy/classifier/reviewer and provider accounting adapter. No authenticated reviewer service, concurrent writer guarantees, malicious plugin isolation, production secret vault, universal redaction or arbitrary covert-channel detection. Missing reference/credential fails closed; no automatic recapture.
- Context accounting bounds only the trusted fixture serialization; ledger-enabled real Ollama accounting is unsupported and fails closed. Configured window and byte length are not proof of a real model token bound. No live inference or performance benchmark required or claimed for M4.
- SQLite uses bounded records and transactional state/event writes; historical invocation evidence does not prove external effect or exactly-once dispatch. Checksums and report pseudonyms are not authentication, anonymization or tamper-proof evidence. Pre-ledger gaps and incomplete prefixes remain explicit.
- Backups are sensitive nonsecret artifacts, 64 MiB and row bounded; require trusted exclusive quiescence and directories and local hard-link support. No production encryption/retention, global disk quota, arbitrary power-loss or directory durability guarantee. Legacy v1/v2 restoration preserves schema before explicit migration of a working copy; matching older binaries were not executed. No host database migration or in-place downgrade.
- R09 real domain evidence acquisition and R12 supervised Divebots integration remain future work. M5 and later require separate decisions and tests; M4 acceptance is not permission for external writes, real identities or credentials.
- Repository became public on 2026-12-15 after Actions usage limit. Full public-history exposure audit remains NOT RUN; owner maintainer with contributor assistance, follow up separately and before real credential use or release. Do not reuse Phase 0 exposed credentials. No license, protection, billing or visibility change proposed.

## Continuing exception E-M1-01

[Approved E-M1-01](m1-acceptance.md) continues to substitute procedural exact-head reviewed PRs, both CI jobs, integrated push verification, no direct/force pushes, dev preservation and reviewed merge-commit promotion for unavailable/unconfigured platform enforcement. Public visibility does not establish enforcement; a writer can bypass procedures. Owner maintainer with contributor assistance; revisit protection options following visibility change and before production or governance changes. No new exception proposed for the synthetic M4 scope.

## Acceptance and promotion procedure

Review this evidence and residual limitations. Maintainer merge of this acceptance PR after both exact candidate jobs PASS constitutes scoped acceptance, subject to integrated push CI and zero candidate/integrated differences. Record exact acceptance receipt before opening main-target PR. Main promotion must use merge commit, not squash; verify main-target CI, candidate content identical to accepted dev, main push CI and both refs immediately afterward. Prior M0/M3 dev disappearance incidents require explicit create-only restoration authorization if dev is absent; never overwrite an existing dev. Record closure on dev, no standalone docs promotion. No M5 implementation before verified M4 closure.

## Final acceptance and promotion receipt

- PR #62 maintainer merge 2026-12-15 21:57:29 UTC. Candidate dbca7814f42491cfb762a91b257a0afd32f35aa1 [CI 49657089052](https://github.com/ShadyLogic/TakleBox/actions/runs/49657089052) PASS both jobs; accepted dev 280aa50e01603d4aba401e0df589cdd6b8a3dee6 [push CI 49657504936](https://github.com/ShadyLogic/TakleBox/actions/runs/49657504936) PASS both jobs, zero file differences.
- PR #63 main-target [CI 49658034825](https://github.com/ShadyLogic/TakleBox/actions/runs/49658034825) PASS both jobs on accepted dev head; pre-merge candidate 99d81e9f6029caf8fb6a33273d5ad85319b213c8 had zero file differences from accepted dev. Merged 2026-12-15 22:06:43 UTC using merge commit ea6ce4b60ed0e2e56ae655d54d65edb1d00f1215, parents former main 7fa9b57ceafbf1c26152f5bc5a6725da1eb606b5 and accepted dev 280aa50e01603d4aba401e0df589cdd6b8a3dee6. [Main push CI 49659324775](https://github.com/ShadyLogic/TakleBox/actions/runs/49659324775) PASS both jobs. Main and accepted dev share exact tree 4b6a7256f5c356e32b549144b9638503a68410cd; zero file differences. Live refs rechecked, dev preserved, no branch incident.
- Closure documentation and M5 design review grouped in a single docs-only PR; no M5 code or host work before exact integrated closure checks. E-M1-01 continues; full public-history exposure audit NOT RUN. No new exception or live authorization.

## Integrated closure receipt

PR #64 exact head 260bcad053741dbefa5d3d3998f9e20d02eb102a [candidate CI 49660694964](https://github.com/ShadyLogic/TakleBox/actions/runs/49660694964) PASS both jobs; integrated dev 3663fe4e819a544d42464b468bdc9672113bd44c [push CI 49660915670](https://github.com/ShadyLogic/TakleBox/actions/runs/49660915670) PASS both jobs. Zero candidate/integrated file differences, main unchanged at ea6ce4b60ed0e2e56ae655d54d65edb1d00f1215, dev preserved. M4 closure complete, M5.0 design accepted.
