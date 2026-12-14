# Roadmap and acceptance gates

Status as of 2026-12-14: Phase 0 recorded; M0 compatibility probe passed and merged; [formal acceptance review](../verification/m0-acceptance.md) pending. All implementation milestones NOT RUN. Maintainer review and exact-candidate evidence required for exits. No next milestone before previous gate or explicit documented exception.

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
- No production runtime source or committed implementation lockfile yet. M0 probe CI passed on PR #3; exact integrated and promotion commit checks remain pending.
- Documentation-based runtime comparison and version-pinned mock experiment completed; SDK-based custom core in ADR 0002 recommended for acceptance. Multi-page wire tests, production lockfile and enforcement verification carried to M1 with explicit maintainer approval; no live-provider or production security claims.
- Maintainer confirmed branch workflow/settings; actual ruleset enforcement and future required CI checks remain unverified. Maintainer decided no project license on 2026-12-14; preserve third-party obligations. Do not alter repository settings implicitly.
- BLOCBIRD has RTX 2080 8 GiB VRAM and 16 GB installed RAM in last observed inventory; 32 GB upgrade pending at observation. Reverify before performance tests.
- Phase 0 live integration is exploratory evidence only, not TakleBox acceptance. Persistent identity reclaim untested; exposed credentials must not be reused.
- Initial implementation stays independent of ScopeWeaver. No production deployment or scheduling without approval.

## Next action
Review the M0 acceptance report and proposed deferrals, merge its PR only with maintainer approval, verify CI on exact dev, then promote dev to main via a reviewed merge-commit PR and verify exact main. Only then create a focused M1 implementation PR. Prefer a minimal vertical slice over scaffolding all future components.
