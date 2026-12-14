# M1 acceptance report (proposed)

Date: 2026-12-14. Disposition: proposed acceptance of the minimal synthetic runtime, subject to maintainer approval of the scope and governance exception, passing exact acceptance PR/integrated dev CI, and verified promotion. M2 NOT RUN. This report does not authorize live execution or deployment.

## Candidate and environment

Implementation baseline: dev b5805b52a7ec0b5ec1884c0953199e2d894454e4, identical file contents to PR #16 final head 206f99c27bd0467e51fcf8467cb085df52238f45. [PR CI 49403221938](https://github.com/ShadyLogic/TakleBox/actions/runs/49403221938), [integrated CI 49403498920](https://github.com/ShadyLogic/TakleBox/actions/runs/49403498920), both jobs PASS. GitHub-hosted Ubuntu, CPython 3.12.16, uv 0.10.0, package 0.1.0.dev0, MCP 2.3.0, Ollama 0.6.5, HTTPX 0.29.0, HTTPX2 2.18.1, PyYAML 6.0.3; pytest 9.0.3. Synthetic provider responses and real loopback MCP wire fixtures, no live model or real services. Test fixtures and workflow versioned with the baseline. No BLOCBIRD/GPU execution required or claimed.

## Acceptance matrix

| Gate | Status | Evidence |
| --- | --- | --- |
| R01 provider and tool interfaces, no service-specific core | PASS within M1 | Core contracts, independent adapters, registry and bounded engine; broader unrelated-service verification reserved for M6 |
| R02 official SDK, namespaced tools, snapshots, ambiguity rejection | PASS within M1 | Pinned MCP adapter, real multi-page discovery, independent endpoints, duplicate/cycle/page-limit/stale-schema tests |
| CLI and config | PASS | Version/help, bounded strict YAML validate, explicit loopback metadata discovery, fixed offline demo; no live run command |
| Ollama contract and bounded mock read-only path | PASS | Mock HTTP responses through actual provider adapter, actual MCP SDK fixture and composed engine, selected structured result and paired messages |
| Transport negative cases | PASS within scope | Actual timeout/cancellation, no retry, cleared snapshot, redirect rejection, disjoint endpoints |
| R20 locked dependencies, English docs and evidence | PASS within scope | 73 package entries, 72 external, 906 artifact hashes; reviewed graph, locked build and both audits; recovery is later milestone |
| SDK regression | PASS | Both SDKs tested in loopback-only namespace, historical S01-S08/S10 probe; separate M1 pagination regression |
| Static and test suite | PASS | Ruff lint/format, strict mypy 21 source files, 55 tests/78 subtests |
| Package and installation | PASS | Runtime-only clean wheel installation, version/help, validation, offline demo with one synthetic successful protocol call and no state-change claim |
| Platform-enforced branch protections and required checks | BLOCKED | Private GitHub Free, no rulesets as clarified by maintainer; proposed exception below |
| Promotion workflow configuration | PASS | CI trigger includes dev and main PRs and pushes |
| Maintainer approval / exact acceptance integration / actual main-target CI / promoted main push | NOT RUN | Required before closure; record actual SHA and run links, verify dev preserved |

## Evidence trail

| PR | Integrated dev SHA (prefix) | Successful integrated run |
| --- | --- | --- |
| 6 bootstrap | 2628bbd5 | 49387556711 |
| 7 contracts | 4fea113d | 49390020624 |
| 8 config | 87832fcb | 49391220955 |
| 9 Ollama | dc99f113 | 49393683593 |
| 10 registry | aef49f2e | 49394371368 |
| 11 MCP | 6efdc09b | 49395885411 |
| 12 engine | 76aad44e | 49399664646 |
| 13 CLI | c3a248dd | 49400640713 |
| 14 wire regressions | bf0c55b0 | 49401341980 |
| 15 development lock | ba0744c6 | 49402936524 |
| 16 promotion trigger | b5805b52 | 49403498920 |

Detailed receipts: m1-bootstrap.md, m1-core-contracts.md, m1-configuration.md, m1-ollama.md, m1-registry.md, m1-mcp-transport.md, m1-engine.md, m1-cli.md and m1-final-gates.md. Commands: committed .github/workflows/m0-compatibility.yml, uv lock --check, locked dependency sync and project sync without separate backend resolution, uv pip check, Ruff, mypy, pytest in unprivileged loopback-only namespace, SDK probe, hash-export pip-audit and locked-backend build plus clean wheel verification. Audits found no known vulnerabilities at final run; earlier pytest advisory fixed without suppression. License metadata inventory is not a legal review. Lock checksum 46bb7aedc1dc06ef0e69fbb633e18b57c8f42555b32dc0101352844bc94a79a5; uv bootstrap and hosted runner not fully artifact-hash-pinned.

## Proposed exception E-M1-01: platform branch enforcement

Maintainer stated private GitHub Free repository, no rulesets. Previous M0 enforcement assumptions superseded. Platform-enforced protections are BLOCKED; do not label them PASS. Maintain private visibility and current plan, no purchase or settings change. Proposed substitute: human-reviewed PRs only; verify exact latest candidate and both successful CI jobs before merge; squash feature PRs to dev; promote via merge commit; verify actual integrated push CI and dev ref; prohibit direct/force pushes, branch deletion and check bypass; resolve review conversations; automatic head deletion previously reported disabled. No destructive enforcement testing. Owner: maintainer with contributor assistance. Residual risk: anyone with sufficient write access can bypass procedures, intentionally or accidentally. Revisit if plan, access membership, deployment exposure or governance needs change, and before production deployment. Approval is pending; merging this acceptance PR after reviewing and agreeing to this exception constitutes approval of E-M1-01 and the scoped M1 implementation, not proof of platform enforcement. If not accepted, do not merge or promote.

## Known limitations and later gates

M1 only provides controlled synthetic fixture calls and loopback discovery. No arbitrary configured execution, live model, persistent identity, real services, general authorization, approval binding, secret handling, durable intent, ledger/recovery, verified domain effects, production isolation or deployment. Provider schema projection supports restricted flat primitive shapes; unsupported schemas fail closed. MCP uses fresh legacy-mode SDK sessions, bounded pagination and normalized response size limits, not comprehensive preparse byte bounds or all protocol versions. Timeout/cancellation cannot prove remote rollback. Broad protocol negotiation and oversized descriptor boundary coverage beyond current tests remain limited; revisit as part of adapter compatibility/hardening before live deployment. R03-R06 M2, R07-R11 M3/M4, real reference and unrelated integrations M5/M6, remaining requirements per roadmap. No new license granted. No live tests authorized.

## Closure instructions

Review acceptance PR and explicit exception. Verify exact PR CI, merge only with maintainer approval, verify integrated dev push and identical tested code. Open dev-to-main promotion PR, verify main-target CI on actual candidate, maintainer merge using merge commit (not squash), verify main push CI and unchanged dev ref. Record exact receipts, then close M1 and start M2. If a check fails, diagnose and fix via focused PR; revert via reviewed PR if needed, never force-push. Preserve limitations and do not claim acceptance or promotion before evidence exists.
