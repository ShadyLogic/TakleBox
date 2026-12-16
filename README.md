# TakleBox

TakleBox is a planned local-first, model-agnostic agentic harness for controlled execution of Model Context Protocol (MCP) tools. The language model proposes actions; the runtime validates, authorizes, executes and records them. Divebots is the first reference integration, not a core dependency.

**Status:** [M0](docs/verification/m0-acceptance.md), [M1](docs/verification/m1-acceptance.md) and [M2](docs/verification/m2-acceptance.md) accepted and promoted. M2 delivers synthetic controlled execution with shared argument validation, default-deny policy, immutable single-use approvals, execution budgets and negative security regression coverage. [M3 credentials/state design accepted](docs/decisions/0004-credentials-state.md); [M3.1 scoped references and managed projection](docs/verification/m3-references.md) merged and verified; [M3.2a scoped store](docs/verification/m3-secret-store.md) merged and verified; [M3.2b reference-bound approvals](docs/verification/m3-reference-approval.md) merged and verified; [M3.2c capture and sanitization](docs/verification/m3-capture.md) merged and verified; [M3.3a state and intent contracts](docs/verification/m3-state-contracts.md) merged and verified; [M3.3b SQLite state](docs/verification/m3-sqlite-state.md) merged and verified; [M3.4a durable executor](docs/verification/m3-durable-executor.md) merged and verified; [M3.4b managed executor](docs/verification/m3-managed-executor.md) merged and verified; [M3.4c application capture](docs/verification/m3-application-capture.md) merged and verified; [M3.5a pending intent recovery](docs/verification/m3-pending-recovery.md) merged and verified; [M3.5b reviewed reconciliation](docs/verification/m3-reconciliation.md) merged and verified; [M3.6 security matrix](docs/verification/m3-security-matrix.md) merged and verified; [M3 accepted and promoted](docs/verification/m3-acceptance.md); exact dev restored after promotion branch incident. [M4 ledger/context/replay design accepted](docs/decisions/0005-ledger-context-replay.md); M4.1-M4.4a merged and verified; [M4.4b replay/reporting](docs/verification/m4-replay.md) merged and verified; [M4.5a backup/restore](docs/verification/m4-backup.md) merged and verified; [M4.5b legacy and runtime restore](docs/verification/m4-restore.md) merged and verified; [M4.6 composed security matrix](docs/verification/m4-security-matrix.md) merged and verified; [M4 accepted and promoted](docs/verification/m4-acceptance.md); [M5 local runtime and reference integration design](docs/decisions/0006-local-runtime-reference-integration.md) accepted; [M5.1 baseline](docs/verification/m5-blocbird-baseline.md) accepted; [M5.2 accounting feasibility](docs/verification/m5-accounting-feasibility.md) investigation complete, trusted accounting BLOCKED; [prepared inference design review](docs/decisions/0007-prepared-local-inference.md) complete; [provider-neutral qualification decision](docs/decisions/0008-qualified-local-inference.md) maintainer-approved; [E1 synthetic contract coverage](docs/verification/m5-e1-prepared-contract.md) PASS; [offline supervised rehearsal](docs/verification/m5-supervised-fixture.md), [operator recovery/reconciliation](docs/verification/m5-recovery-cli-plan.md) and [offline credential lifecycle regression](docs/verification/m5-credential-lifecycle.md) integrated and verified. Live execution BLOCKED. No live inference, real service execution, production security guarantees or deployment have been validated.

## Goals
- Reuse the same runtime with unrelated MCP servers and different inference providers.
- Separate agent personality and objectives from credentials, policy, state and execution.
- Support supervised, bounded autonomous sessions with auditable outcomes.
- Prefer deterministic validation and state transitions over model narration.
- Run locally without mandatory cloud services; remote MCP calls are explicitly authorized.

## Documentation
| Document | Purpose |
| --- | --- |
| [AGENTS.md](AGENTS.md) | Contributor and coding-agent instructions |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Branch, review and validation workflow |
| [Architecture](docs/architecture/system-design.md) | Components, boundaries and data flow |
| [Requirements](docs/specifications/requirements.md) | Functional and nonfunctional contracts |
| [Interface contracts](docs/specifications/interfaces.md) | Provider, tool, integration and storage seams |
| [Execution and state](docs/specifications/execution-state.md) | Outcomes, policy, ledger and recovery |
| [Configuration](docs/specifications/configuration.md) | Versioned YAML configuration; proposed extensions |
| [Threat model](docs/security/threat-model.md) | Trust boundaries, abuse cases and mitigations |
| [Verification](docs/verification/test-strategy.md) | Acceptance evidence and test approach |
| [M0 SDK compatibility](docs/verification/m0-sdk-compatibility.md) | Isolated compatibility experiment and evidence gates |
| [M0 acceptance](docs/verification/m0-acceptance.md) | Accepted foundation and final promotion evidence |
| [M1 bootstrap](docs/verification/m1-bootstrap.md) | Initial package, lock and CI validation |
| [M1 core contracts](docs/verification/m1-core-contracts.md) | Provider/transport boundaries and invariant checks |
| [M1 configuration](docs/verification/m1-configuration.md) | Parser validation, dependency-lock preparation and remaining gates |
| [M1 Ollama adapter](docs/verification/m1-ollama.md) | Initial provider implementation and mock contract checks |
| [M1 registry](docs/verification/m1-registry.md) | Namespaced snapshots, aliases and explicit schema projection |
| [M1 MCP transport](docs/verification/m1-mcp-transport.md) | Loopback SDK adapter and wire pagination fixtures |
| [M1 engine](docs/verification/m1-engine.md) | Bounded synthetic read-only orchestration and composed SDK fixture |
| [M1 CLI](docs/verification/m1-cli.md) | Offline validation/demo and explicit discovery |
| [M1 verification](docs/verification/m1-final-gates.md) | Final verification gates and transport regressions |
| [M1 acceptance](docs/verification/m1-acceptance.md) | Final acceptance and promotion evidence, approved exception |
| [Roadmap](docs/roadmap/milestones.md) | Milestones, gates and project status |
| [Architecture decisions](docs/decisions/0001-foundation.md) | Proposed technology choices and unresolved questions |
| [Phase 0 experiments](docs/experiments/phase-0.md) | Sanitized observations from local model trials |
| [Divebots profile](docs/integrations/divebots.md) | Reference integration requirements |
| [Runtime landscape](docs/research/runtime-landscape.md) | Evidence-based framework comparison and compatibility spike plan |
| [ADR 0002](docs/decisions/0002-runtime-selection.md) | Accepted build-vs-reuse decision |
| [ADR 0003](docs/decisions/0003-controlled-execution.md) | Accepted M2 controlled execution design |
| [M2.1 validation](docs/verification/m2-validation.md) | Shared bounded schema and argument validation |
| [M2.2 policy](docs/verification/m2-policy.md) | Immutable actions and trusted local authorization contracts |
| [M2.3 approval](docs/verification/m2-approval.md) | Single-use run-local approval binding and expiry |
| [M2.4 budgets](docs/verification/m2-budget.md) | Cumulative execution reservations, deadlines, rate and cancellation |
| [M2.5 controlled execution](docs/verification/m2-controlled-execution.md) | Single synthetic dispatch path and integrated guards |
| [M2.6 security verification](docs/verification/m2-security-matrix.md) | Negative security matrix and exact integrated evidence |
| [M2 acceptance](docs/verification/m2-acceptance.md) | Final scoped acceptance, promotion evidence and residual limitations |
| [ADR 0004](docs/decisions/0004-credentials-state.md) | Accepted M3 credential, verified state and recovery design |
| [M3.1 references](docs/verification/m3-references.md) | Scoped reference and managed projection contracts |
| [M3.2a secret store](docs/verification/m3-secret-store.md) | Synthetic scoped store and exact generation lifecycle |
| [M3.2b reference approvals](docs/verification/m3-reference-approval.md) | Versioned reference-bound action and approval freshness |
| [M3.2c capture](docs/verification/m3-capture.md) | Scoped capture staging and bounded selected result sanitization |
| [M3.3a state contracts](docs/verification/m3-state-contracts.md) | Verified snapshots, deltas, provenance and dispatch intent |
| [M3.3b SQLite state](docs/verification/m3-sqlite-state.md) | Durable intent, atomic state transitions and unresolved guards |

## Non-goals
TakleBox is not an inference engine, MCP protocol implementation, model training platform, unrestricted shell agent, GUI, distributed orchestration system or replacement for ScopeWeaver. Do not imply authorization to access external systems merely because a tool is discoverable.

## Developer bootstrap

Use Python 3.12 and uv 0.10.0. M1.8b development tools are included in the reviewed and verified project lock. From the repository root:

```sh
uv sync --locked --no-install-project
uv sync --locked --no-build-isolation
uv run --locked --no-sync taklebox --version
uv run --locked --no-sync taklebox --help
```

The M1.7 CLI supports:

```sh
uv run --locked --no-sync taklebox validate examples/agent.yaml
uv run --locked --no-sync taklebox demo
# Only against an operator-authorized local synthetic MCP fixture:
uv run --locked --no-sync taklebox discover examples/agent.yaml --server fixture
```

Validation and the fixed in-memory demo are offline. Discovery requires a configured literal loopback endpoint and explicit server selection; the example does not start a server. Discovery exposes metadata only, not callable authority. No real inference or live tool execution command is enabled. Do not deploy or provide credentials. See [CLI verification](docs/verification/m1-cli.md) for limitations.

M5.2c introduces offline replay of an existing exact canonical run export:

```sh
uv run --locked --no-sync taklebox replay /path/to/run-export.json
```

Use an operator-selected quiescent regular file in a trusted local directory. The command validates the original export and prints only the bounded historical report (not raw evidence or reconstructed state). It does not open a database or dispatch tools. Exit 0 means replay validated, not that the historical run succeeded. See [offline operator replay](docs/verification/m5-offline-replay-cli.md).

Inspect a closed, quiescent v3 database using explicit nonsecret scope metadata:

```sh
taklebox ledger inspect state.sqlite3 --agent agent --server fixture --destination local --run-id run
taklebox ledger export state.sqlite3 --agent agent --server fixture --destination local --run-id run --output run.json
```

The inspection command prints the historical replay report; export creates a private canonical file without overwriting an existing path. These are offline tools, not recovery commands. Scope metadata in command arguments may be visible to local process observers; never use credentials in arguments. See [ledger CLI](docs/verification/m5-ledger-cli.md).

Explicit offline recovery and reviewed reconciliation require a closed existing v3 database, trusted directories, stopped exclusive ownership and a fresh verified private backup directory. These commands never retry external actions:

```sh
taklebox ledger recover DATABASE --agent AGENT --server SERVER --destination DEST \
  --backup-dir NEW_DIRECTORY --confirm-exclusive --apply
taklebox ledger reconcile DATABASE --agent AGENT --server SERVER --destination DEST \
  --review PRIVATE_FILE --backup-dir ANOTHER_NEW_DIRECTORY \
  --confirm-exclusive --confirm-reviewed --apply
```

Review input must be actual operator-reviewed canonical application evidence, not a model assertion. Historical UNKNOWN is preserved; reconciliation cannot add credentials. See [record format and limitations](docs/verification/m5-recovery-cli-plan.md). M5.2c integrated; E1 synthetic coverage verified, E2-E5 NOT RUN. Live inference and real credential use remain BLOCKED.

The configuration-driven supervised rehearsal is also offline:

```sh
taklebox supervise-fixture examples/agent.yaml --server fixture \
  --state-dir NEW_PRIVATE_DIRECTORY --confirm-synthetic
```

Use an operator-owned trusted parent directory on mounted data storage on BLOCBIRD. The command creates a new private ledger; configured endpoints are fixture markers only and are never contacted. A foreground canonical Linux terminal must review each effective action and enter the full action digest before its deadline. Missing or invalid approval denies the call. The fixed provider and transport are synthetic, not a qualified local inference adapter. Inspect or export the closed ledger with agent/server `fixture`, destination `synthetic-fixture` and the reported run ID. See [rehearsal scope and evidence](docs/verification/m5-supervised-fixture.md). Real terminal usability on BLOCBIRD and qualified live composition remain NOT RUN.

## License
 TakleBox has no project license by maintainer decision (2026-12-14). No LICENSE file or open-source grant is intended. Third-party dependency license obligations remain applicable.

M5 deadline design: [ADR 0010](docs/decisions/0010-inference-admission-deadline.md) records the agreed atomic admission and late-result rejection boundary. Prior stock server remains blocked; library-backed worker reassessment is next. No live provider qualified or enabled.

[Offline worker admission candidate](docs/verification/m5-worker-admission.md): revised library source assessment, private worker boundary design and synthetic single-use admission primitive. No native provider, IPC, process supervision or real inference enabled.
