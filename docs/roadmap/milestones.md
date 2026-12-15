# Roadmap and acceptance gates

Status as of 2026-12-15: Phase 0 recorded; [M0 accepted and promoted](../verification/m0-acceptance.md); M1.1 merged and verified; M1.2 core contracts merged and verified; M1.3 configuration merged and verified; M1.4 Ollama adapter merged and verified; M1.5a registry merged and verified; M1.5b MCP transport merged and verified; M1.6 bounded fixture engine merged and verified; M1.7 CLI merged and verified; M1.8 implementation verification complete; [M1 accepted and promoted](../verification/m1-acceptance.md). M2 design accepted via PR #19; [M2.1 shared validation](../verification/m2-validation.md) merged and verified; [M2.2 policy](../verification/m2-policy.md) merged and verified; [M2.3 approval](../verification/m2-approval.md) merged and verified; [M2.4 budget](../verification/m2-budget.md) merged and verified; [M2.5 controlled execution](../verification/m2-controlled-execution.md) merged and verified; [M2.6 security verification](../verification/m2-security-matrix.md) merged and verified; [M2 accepted and promoted](../verification/m2-acceptance.md). [M3 design accepted](../decisions/0004-credentials-state.md); [M3.1](../verification/m3-references.md) merged and verified; [M3.2a](../verification/m3-secret-store.md) merged and verified; [M3.2b candidate](../verification/m3-reference-approval.md) in review; remaining M3.2-M3.6 and M4-M12 NOT RUN. Maintainer review and exact-candidate evidence required for exits. No next milestone before previous gate or explicit documented exception.

| Milestone | Deliverables and exit criteria | Requirements |
| --- | --- | --- |
| M0 Foundation | Reviewed architecture, requirements, contracts, threat model, test strategy, decisions and alternatives assessment; resolve license/branch workflow and initial compatibility questions | R20 |
| M1 Minimal runtime | CLI, Ollama adapter, official MCP SDK Streamable HTTP, namespaced discovery, bounded mock read-only call; provider/transport contract tests | R01-R02 |
| M2 Controlled execution | Projected/final schema checks, deny-by-default, approval binding, budgets, cancellation, negative security tests; no unsafe live writes | R03-R06 |
| M3 Credentials/state | Secret reference capture/injection/redaction, verified transitions, durable intent, unknown outcomes, crash and canary tests | R07-R09 |
| M4 Ledger/context/replay | Atomic event/delta persistence, sanitized replay, context limit tests, evidence-grounded reports and restore tests | R08-R11 |
| M5 Divebots reference | Domain adapter, fixtures for all observed failures, supervised live visit with verified check-in/actions/departure and no exposed credentials | R12 |
| M6 Unrelated MCP | Independent read-only fixture server and, if authorized, real unrelated server; no core code changes required to integrate; same policy/ledger tests | R01,R13 |
| M7 Persistent memory | Opt-in per-agent memory, provenance, retention/delete, identity reclaim using scoped secret, cross-session tests | R14 |
| M8 Isolation | Rootless deployment, egress and mount restrictions, least privilege, threat review, negative isolation tests | R15 |
| M9 Concurrent agents | Separate identities/state/quotas; concurrency, crash, cancellation and contention tests | R16 |
| M10 Scheduling | Explicit scheduled grants, leases, overlap protection, stop/recovery and bounded offline tests | R17 |
| M11 Providers | Second inference adapter passes shared contract suite; no core specialization | R18 |
| M12 Evaluation | Repeatable comparisons with controlled fixtures, transparent metrics, limitations and reproducibility | R19 |

## Current blockers and decisions
- M0 exact integrated dev and promoted main checks passed. M1.1 package bootstrap passed exact dev CI. M1.2 passed exact integrated dev CI. M1.3 introduces bounded YAML parsing, typed config, endpoint restrictions and explicit grant definitions. M1.3 passed exact dev CI. M1.4 passed exact dev CI with locked Ollama/HTTPX dependencies. M1.5a passed exact dev CI. M1.5b passed exact dev CI with locked MCP dependencies and wire pagination fixtures. M1.6 passed exact integrated dev CI with composed SDK fixture. M1.7 passed exact integrated dev CI with offline validation and demo plus explicit loopback discovery. M1.8a transport regression tests passed exact integrated dev CI; M1.8b development lock passed exact integrated dev CI; M1.8c promotion-check trigger passed exact integrated dev CI. Main-target PR and promoted main push CI passed; M1 accepted and promoted with dev preserved. M2 synthetic controlled execution and negative tests verified; acceptance and main promotion passed, dev preserved.
- Documentation-based runtime comparison and version-pinned mock experiment completed; SDK-based custom core in ADR 0002 accepted. Multi-page wire tests, production lockfile and enforcement verification carried to M1 with explicit maintainer approval; no live-provider or production security claims.
- Maintainer clarified private GitHub Free repository has no rulesets. Approved M1 exception E-M1-01 substitutes procedural controls for platform enforcement; platform enforcement remains BLOCKED. No mandatory status checks or deletion protection claim. Maintainer decided no project license on 2026-12-14; preserve third-party obligations. Do not alter repository settings implicitly.
- BLOCBIRD has RTX 2080 8 GiB VRAM and 16 GB installed RAM in last observed inventory; 32 GB upgrade pending at observation. Reverify before performance tests.
- Phase 0 live integration is exploratory evidence only, not TakleBox acceptance. Persistent identity reclaim untested; exposed credentials must not be reused.
- Initial implementation stays independent of ScopeWeaver. No production deployment or scheduling without approval.

## Next action
M3.2a merged and integrated CI passed. Verify M3.2b reference-bearing action and approval binding before M3.2c capture and sanitization. No live credentials or deployment.
