# TakleBox

TakleBox is a planned local-first, model-agnostic agentic harness for controlled execution of Model Context Protocol (MCP) tools. The language model proposes actions; the runtime validates, authorizes, executes and records them. Divebots is the first reference integration, not a core dependency.

**Status:** [M0 accepted and promoted](docs/verification/m0-acceptance.md); M1.1 bootstrap and M1.2 core contracts merged and verified; M1.3 configuration merged and verified; M1.4 Ollama adapter merged and verified; M1.5a registry merged and verified; M1.5b MCP transport merged and verified; M1.6 bounded fixture engine candidate in review. No live inference, tool execution, production security guarantees or deployment have been validated.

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
| [Roadmap](docs/roadmap/milestones.md) | Milestones, gates and project status |
| [Architecture decisions](docs/decisions/0001-foundation.md) | Proposed technology choices and unresolved questions |
| [Phase 0 experiments](docs/experiments/phase-0.md) | Sanitized observations from local model trials |
| [Divebots profile](docs/integrations/divebots.md) | Reference integration requirements |
| [Runtime landscape](docs/research/runtime-landscape.md) | Evidence-based framework comparison and compatibility spike plan |
| [ADR 0002](docs/decisions/0002-runtime-selection.md) | Accepted build-vs-reuse decision |

## Non-goals
TakleBox is not an inference engine, MCP protocol implementation, model training platform, unrestricted shell agent, GUI, distributed orchestration system or replacement for ScopeWeaver. Do not imply authorization to access external systems merely because a tool is discoverable.

## Developer bootstrap

Use Python 3.12 and uv 0.10.0 for the initial package. From the repository root:

```sh
uv sync --locked
uv run --locked taklebox --version
uv run --locked taklebox --help
```

Only CLI version/help are implemented. M1.3 adds a configuration API and [synthetic example](examples/agent.yaml), not a running agent or validate CLI yet. All other commands are rejected. This is not an agent runtime yet; do not deploy or provide real credentials. See [M1 bootstrap](docs/verification/m1-bootstrap.md) for development checks and limitations.

## License
 TakleBox is private and has no project license by maintainer decision (2026-12-14). No LICENSE file or open-source grant is intended. Third-party dependency license obligations remain applicable.
