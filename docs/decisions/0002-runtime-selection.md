# ADR 0002 - Runtime selection

Date: 2026-12-14. Status: accepted by maintainer through PR #4 and verified M0 promotion PR #5, within documented mock scope.

## Decision

Build a minimal serial orchestration core using the official MCP SDK and official Ollama client behind independently testable ports. Use standard Python/SQLite and narrowly scoped validation libraries. Do not adopt a full agent framework as a required dependency initially. The runtime owns authorization, approvals, credentials, dispatch, application outcome interpretation, state and evidence; no provider or integration can call tools around that boundary.

## Rationale

See [runtime assessment](../research/runtime-landscape.md). Existing frameworks offer useful orchestration primitives, but they do not establish conformance to our specific external-effect and secret-handling requirements without additional evidence. A narrow single-agent slice avoids paying the complexity cost of multi-agent graphs before they are needed. PydanticAI is the leading alternative for a provider abstraction; LangGraph is a future option for complex workflows if the central executor can be retained.

## Consequences and acceptance

We own the reliability-critical loop and associated testing/maintenance. SDKs remain replaceable; do not leak SDK types across public core interfaces. Prefer direct local Ollama configuration, including explicit context limits; no mandatory cloud service or telemetry. Review locked dependency closure and advisories before installation. The mock spike specified in the assessment must pass before claiming the selection verified. The maintainer chose no project license on 2026-12-14. The compatibility evidence is recorded in [M0 acceptance](../verification/m0-acceptance.md). M0 acceptance and promotion gates passed on 2026-12-14; implementation and live validation remain future gates. No implementation or live network actions are authorized by this ADR alone.

Revisit if the mock spike fails, if provider maintenance becomes excessive, or if multi-step graph needs justify an orchestration library. Any replacement must pass the same contracts and preserve the central execution boundary.
