# Verification strategy

Status: M0-M3 scoped synthetic tests implemented and run; see individual acceptance records. Later milestone suites remain planned unless separately evidenced. Tests must use isolated temporary stores, fake inference providers, SDK-compatible mock MCP servers and synthetic identities. Default CI denies live external tool calls and contains no real credentials.

| Suite | Evidence |
| --- | --- |
| Unit | Schema validation, namespace mapping, predicates, reducer, limits, context packing, redaction |
| Contract | Provider tool-call/finish/error normalization; MCP discovery/pagination, schema changes, hooks, storage atomicity and versions |
| Integration | End-to-end mock provider -> policy -> MCP -> ledger/state -> sanitized model result |
| Security | Injection, secret canaries, denied/destructive calls, cross-agent/server leakage, approval mismatch, untrusted URLs and plugin rejection |
| Recovery | Kill between intent/dispatch/result/commit; restart UNKNOWN; no duplicate writes; backup/restore and migration |
| Regression | Reproduce Phase 0 wrong seat, prerequisite errors, attribution, phantom recipient, rejected engraving, denied departure, context overflow |
| Extensibility | Second unrelated service works using configuration/adapter only; core diff inspected |
| Performance | Record token usage, tool latency, error/success and resource use; explicit environment and model digest |

## Live checks
Only operator-approved manual runs using isolated test identities and bounded actions after mock gates. Never use exposed Phase 0 credentials. Confirm server response, not UI checkmarks. Record approved/denied attempts, classified outcomes, exact tested SHA, config/schema versions, model digest, prompt, host RAM/VRAM, and sanitized source events. No destructive tests against real services.

## Acceptance record template
Milestone / requirement IDs; candidate SHA; environment; fixture versions; commands and CI links; per-gate PASS/FAIL/SKIPPED/BLOCKED/NOT RUN; defects, residual risks and rollback; maintainer decision. No green mock run substitutes for required live verification. For docs M0, check relative links, terminology, requirement/gate traceability, security boundaries, absence of secrets and reviewed alternatives. GitHub Actions runs both locked jobs on dev/main PRs and pushes. Actual main-target execution and promoted main push passed at M1, M2 and M3 promotion (see m1-acceptance.md, m2-acceptance.md and m3-acceptance.md). Checks are procedural requirements on the private GitHub Free repository, not platform-enforced merge gates.

M2 security and regression acceptance matrix: [ADR 0003](../decisions/0003-controlled-execution.md). M2.1-M2.5 merged and verified; see [M2.5 receipt](m2-controlled-execution.md). [M2.6 negative security verification](m2-security-matrix.md) merged and verified; [M2 accepted and promoted](m2-acceptance.md); M3 scoped verification subsequently passed.

M3 scoped R07-R09 verification: [ADR 0004](../decisions/0004-credentials-state.md). Credential projection/scope/version checks, canary scanning, verified state/intent atomicity, restart and reconciliation matrices passed within the documented synthetic scope. Keep existing M2 gates; no live secret or service evidence.

[M3.1 reference and managed projection matrix](m3-references.md) merged and verified. [M3.2a scoped store](m3-secret-store.md) merged and verified; [M3.2b reference approvals](m3-reference-approval.md) merged and verified. [M3.2c capture and sanitization](m3-capture.md) merged and verified. [M3.3a state and intent contracts](m3-state-contracts.md) merged and verified; [M3.3b SQLite state](m3-sqlite-state.md) merged and verified; [M3.4a durable executor](m3-durable-executor.md) merged and verified. [M3.4b managed executor](m3-managed-executor.md) merged and verified. [M3.4c application capture](m3-application-capture.md) merged and verified. [M3.5a pending recovery](m3-pending-recovery.md) merged and verified; [M3.5b reviewed reconciliation](m3-reconciliation.md) merged and verified. [M3.6 security matrix](m3-security-matrix.md) merged and verified; [M3 accepted and promoted](m3-acceptance.md). M4 complete ledger, bounded context, replay, reporting and restore verification remain NOT RUN.

M4 proposed verification: [ADR 0005](../decisions/0005-ledger-context-replay.md) defines typed ledger/refusal/approval evidence, atomic state/ledger transactions, deterministic context packing with trusted provider bounds, offline replay/reporting and backup/restore matrices. All M4 tests NOT RUN. Existing M0-M3 checks remain required; no live-service or production claim.

M4.1a candidate: [typed ledger records and canonical codec](m4-ledger-records.md). Lifecycle validation, storage and integration remain NOT RUN.

M4.1a [typed ledger records](m4-ledger-records.md) merged and verified. M4.1b [bounded lifecycle validation](m4-ledger-lifecycle.md) candidate; persistence, query and executor composition NOT RUN.

M4.1b [lifecycle validation](m4-ledger-lifecycle.md) merged and verified. M4.2a1 [SQLite v3 migration](m4-sqlite-migration.md) candidate; ledger append/query and atomic executor composition NOT RUN.

M4.2a1 [SQLite v3 migration](m4-sqlite-migration.md) merged and verified. M4.2a2 [ledger persistence](m4-ledger-persistence.md) candidate; atomic effect/state operations and executor composition NOT RUN.

M4.2a2 [ledger persistence](m4-ledger-persistence.md) merged and verified. M4.2b1 [atomic dispatch and terminal](m4-ledger-atomic.md) candidate; linked recovery/reconciliation and executor composition NOT RUN.

M4.2b1 [atomic dispatch and terminal](m4-ledger-atomic.md) merged and verified. M4.2b2 [atomic recovery and reconciliation](m4-ledger-recovery.md) candidate; executor composition NOT RUN.

M4.2b2 [atomic recovery and reconciliation](m4-ledger-recovery.md) merged and verified. M4.2b3 [controlled executor ledger](m4-ledger-executor.md) candidate; full composed acceptance and remaining M4 gates NOT RUN.

M4.2b3 [controlled executor ledger](m4-ledger-executor.md) merged and verified. M4.2c [composed integration matrix](m4-ledger-integration.md) candidate; context packing, replay, backup/restore and milestone acceptance NOT RUN.

M4.2c [composed integration matrix](m4-ledger-integration.md) merged and verified. M4.3a [pure context packer](m4-context-packer.md) candidate; trusted accounting/window and executor composition NOT RUN.

M4.3a [pure context packer](m4-context-packer.md) merged and verified. M4.3b [trusted input accounting](m4-input-accounting.md) candidate; executor composition and cumulative budget verification NOT RUN.

M4.3b [trusted input accounting](m4-input-accounting.md) merged and verified. M4.3c [bounded executor context](m4-context-executor.md) candidate; offline replay, backup/restore and M4 acceptance NOT RUN.

M4.3c [bounded executor context](m4-context-executor.md) merged and verified. M4.4a [offline export](m4-run-export.md) candidate; replay reports, backup/restore and final matrix NOT RUN.

M4.4a [offline export](m4-run-export.md) merged and verified. M4.4b [offline replay/reporting](m4-replay.md) candidate; backup/restore and final matrix NOT RUN.

M4.4b [offline replay/reporting](m4-replay.md) merged and verified. M4.5a [bounded v3 backup/restore](m4-backup.md) candidate; migration and restored-runtime recovery/credential matrix and M4.6 remain NOT RUN.

M4.5a [bounded v3 backup/restore](m4-backup.md) merged and verified. M4.5b [legacy and runtime restore](m4-restore.md) candidate; M4.6 and M4 acceptance remain NOT RUN.

M4.5b [legacy and runtime restore](m4-restore.md) merged and verified; M4.6 [composed security matrix](m4-security-matrix.md) candidate. Separate acceptance and promotion NOT RUN.

M4.6 [composed security matrix](m4-security-matrix.md) merged and verified, both required jobs PASS on candidate and integrated dev; [M4 acceptance review](m4-acceptance.md) proposed, maintainer approval and promotion pending. No live service, production accounting or deployment verification.

M4 accepted and promoted via PRs #62 and #63; see [final receipt](m4-acceptance.md). [M5 design](../decisions/0006-local-runtime-reference-integration.md) and [BLOCBIRD baseline runbook](m5-blocbird-baseline.md) proposed. M5 local runtime, real inference and reference integration tests NOT RUN. Local inference and same ledger-enabled executor are mandatory, not replaceable with an offline fixture demo.

M5.0 accepted via PR #64 (candidate CI 49660694964, integrated 49660915670, both jobs PASS, zero differences). M5.1 [baseline receipt](m5-blocbird-baseline.md) technical PASS per host report, maintainer acceptance proposed. M5.2 [accounting feasibility](m5-accounting-feasibility.md) first; live execution BLOCKED, no synthetic accounting substitution.

M5.1 PR #65 acceptance and integrated CI PASS. M5.2a feasibility investigation complete per operator receipt; no trusted preflight established. [ADR 0007 design review](../decisions/0007-prepared-local-inference.md) proposed, E1-E5 NOT RUN. Existing Ollama unsupported behavior retained; no live execution approval.

M5.2c offline [replay CLI](m5-offline-replay-cli.md) candidate: same validated historical report, bounded regular-file input, no database/recovery/provider/dispatch access. This independent operator increment precedes live accounting implementation; remaining CLI inspection/export, recovery and M5.2b/d/e NOT RUN.

M5.2c replay CLI PR #67 integrated and verified; 281 tests and 448 subtests. [Ledger inspection/export CLI](m5-ledger-cli.md) candidate uses existing historical validator and read-only v3 opening, create-only private export. Recovery/reconciliation and live execution NOT RUN.

M5.2c ledger inspection/export PR #68 verified (285 tests, 448 subtests). ADR 0007 review complete; [ADR 0008](../decisions/0008-qualified-local-inference.md) records maintainer-approved provider-neutral qualification. [E1 offline prepared-request contract](m5-e1-prepared-contract.md) candidate adds synthetic lifecycle tests; E2-E5 NOT RUN, real accounting/live execution BLOCKED.

PRs #70-74 verified E1 synthetic and independent offline operator work. [ADR 0010](../decisions/0010-inference-admission-deadline.md) revises the E4 deadline property only: test zero evaluation on refused admission, valid admission followed by delayed native entry, post-admission deadline/cancellation, no late-result dispatch, no refund, bounded cleanup and failure. E2 exact parity and E3 full capacity unchanged; E2-E4 experiments NOT RUN, E5 BLOCKED. No deletion of prior assertions or implicit qualification.
