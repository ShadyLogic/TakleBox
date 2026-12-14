# ADR 0001 - Foundation and technology choices

Date: 2026-12-14. Status: proposed, pending maintainer review.

## Context
Local Ollama experiments with Divebots showed tool selection, context exhaustion, credential confusion, error misinterpretation and narrative divergence. The project needs reusable controlled execution rather than a service-specific bot.

## Proposed decisions
- Python, with initial target Python 3.12 subject to SDK/dependency compatibility checks; avoid requiring host system Python 3.14. Use uv for locked reproducible environments.
- Official MCP Python SDK, Streamable HTTP first; no custom MCP implementation. Ollama API adapter first; provider-independent contracts.
- Pydantic for typed config/data, JSON Schema for tool validation, asyncio for I/O, SQLite for state/ledger and optional memory. Typer/Rich CLI if useful; keep dependencies minimal. YAML with safe loader. Pytest for tests. GitHub Actions for CI after implementation. OpenTelemetry optional, sanitized and off by default. Rootless container deployment later; PostgreSQL only when shared storage is justified.
- Deterministic execution pipeline, declarative profiles and trusted extension hooks. Default deny, approvals, secret isolation and evidence levels. Separate runtime from ScopeWeaver.
- Maintainer confirmed dev integration and main promotion workflow on 2026-12-14; see CONTRIBUTING.md. Enforcement and status-check gates still need verification.

## Alternatives
Reuse an existing agent framework or MCP client rather than building orchestration from scratch; compare against requirements in runtime-landscape.md. Existing ollmcp is useful for exploratory visits but observed behavior motivates stronger state and validation boundaries; its extensibility has not been fully assessed. Consider a small library wrapping existing components instead of a standalone framework. PostgreSQL, GUI, distributed orchestration and custom protocol are deferred due to complexity.

## Consequences and reversal
Python/SQLite simplify local prototyping but require compatibility and crash tests. In-process plugins are trusted code. Storage and provider ports prevent early vendor lock-in; document migration if contracts evolve. No guarantee of application effects without domain evidence. Revisit choices after alternatives evaluation and minimal vertical slice. Maintainer decided no project license on 2026-12-14. Do not add one or imply redistribution permission; preserve third-party obligations. Dependency versions require review.
