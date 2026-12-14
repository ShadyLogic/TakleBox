# TakleBox

TakleBox is a planned local-first, model-agnostic agentic harness for controlled execution of Model Context Protocol (MCP) tools. The language model proposes actions; the runtime validates, authorizes, executes and records them. Divebots is the first reference integration, not a core dependency.

**Status:** M0 foundation and isolated SDK compatibility verified within the documented scope; [acceptance review](docs/verification/m0-acceptance.md) pending. No runtime, security guarantees, or production deployment are implemented yet.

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
| [Configuration](docs/specifications/configuration.md) | Proposed declarative configuration and extensions |
| [Threat model](docs/security/threat-model.md) | Trust boundaries, abuse cases and mitigations |
| [Verification](docs/verification/test-strategy.md) | Acceptance evidence and test approach |
| [M0 SDK compatibility](docs/verification/m0-sdk-compatibility.md) | Isolated compatibility experiment and evidence gates |
| [M0 acceptance](docs/verification/m0-acceptance.md) | Exact-candidate evidence, proposed disposition and promotion gates |
| [Roadmap](docs/roadmap/milestones.md) | Milestones, gates and project status |
| [Architecture decisions](docs/decisions/0001-foundation.md) | Proposed technology choices and unresolved questions |
| [Phase 0 experiments](docs/experiments/phase-0.md) | Sanitized observations from local model trials |
| [Divebots profile](docs/integrations/divebots.md) | Reference integration requirements |
| [Runtime landscape](docs/research/runtime-landscape.md) | Evidence-based framework comparison and compatibility spike plan |
| [ADR 0002](docs/decisions/0002-runtime-selection.md) | Proposed build-vs-reuse decision |

## Non-goals
TakleBox is not an inference engine, MCP protocol implementation, model training platform, unrestricted shell agent, GUI, distributed orchestration system or replacement for ScopeWeaver. Do not imply authorization to access external systems merely because a tool is discoverable.

No installation commands are provided until a runnable implementation exists. TakleBox is private and has no project license by maintainer decision (2026-12-14). No LICENSE file or open-source grant is intended. Third-party dependency license obligations remain applicable.
