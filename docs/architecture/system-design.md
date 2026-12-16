# System design

Status: proposed M0 baseline. See [requirements](../specifications/requirements.md), [contracts](../specifications/interfaces.md) and [threat model](../security/threat-model.md).

## Context and boundaries
TakleBox mediates between inference providers and external tools; neither can issue privileged runtime instructions. The operator defines agent identity, capabilities, approval policy and budgets. Initial host: BLOCBIRD using a qualified local inference provider, with no dependency on ScopeWeaver or exposed inference listener. Ollama remains an adapter; see [ADR 0008](../decisions/0008-qualified-local-inference.md).

```text
Operator / CLI / config
          |
   Orchestrator ---- Context builder ---- Provider adapter ---- Qualified local model
          |
   Tool registry ---- Policy + approval
          |
   Executor ---- Secret resolver ---- Integration hooks
          |
   Generic MCP client ---- Allowed MCP servers
          |
   Result classifier ---- State + ledger ---- Memory / reports
```

## Components and ownership
| Component | Owns | Must not own |
| --- | --- | --- |
| Orchestrator | Bounded loop, cancellation, stop conditions | Raw credentials, direct network execution |
| Provider | Normalized messages, tool proposals, usage, errors | Tool authorization |
| MCP client | SDK lifecycle, discovery, transports, calls | Domain policy |
| Registry | Namespaced tool descriptors, schema snapshot/version | Unrestricted capability grants |
| Policy/approval | Grants, risk, action binding, budgets | Model-controlled overrides |
| Executor | Validation, dispatch, classification, commit | Unchecked plugin execution paths |
| Secret resolver | Secret references, scoped injection, redaction | Model-visible secret storage |
| Integration | Domain schema projection, result semantics, state reducers | Policy bypass |
| State/ledger | Durable verified events and derived state | Narrative claims as facts |
| Context builder | Token budgeting, provenance, bounded external results | Silent removal of important errors |
| Memory | Scoped retrieval, provenance, retention | New grants or verified state |
| Observability | Sanitized metrics/traces | Sensitive payload capture by default |
| Scheduler (future) | Bounded triggers, leases and operator cancellation | Unapproved actions |

## Integration levels
1. Native MCP: configuration-only discovery and execution for compatible tools. Unknown effect defaults to approval/deny according to policy; generic success is only protocol-level unless an authoritative contract establishes application success.
2. Declarative profile: schema projection, secret bindings, result selectors/classifiers and deterministic prerequisites/reducers with a small non-executable expression vocabulary.
3. Trusted programmable adapter: versioned hooks for complex domain semantics, loaded only from operator-approved code. Revalidate and authorize final action after hooks. In-process extensions are trusted, not isolated; out-of-process isolation is future work.

## Data flow
Discover and snapshot tools; expose only allowed projected schemas; build bounded context; request model proposal; resolve exact server/tool; validate, transform, authorize, obtain approval if needed, resolve secrets, validate and dispatch; classify result; commit ledger and derived state; redact and bound context; repeat or stop. See execution-state.md for crash semantics.

## Deployment and evolution
Start with CLI, one agent/run, SQLite and qualified loopback inference. MCP Streamable HTTP first; stdio only with explicit operator-pinned commands and isolation. Multiple servers have independent credentials, sessions and namespaces. No automatic trust inheritance across servers. Future concurrent agents require storage isolation, leases, rate limiting and cancellation. Keep scheduling, cloud providers and distributed deployments outside initial scope.

Suggested source layout: src/taklebox/{core,providers,mcp,execution,policies,credentials,state,context,memory,events,storage,telemetry,integrations,cli}; examples/{divebots,generic-mcp}; tests/{unit,contract,integration,security,regression}; docs/{architecture,specifications,decisions,roadmap,security,verification,experiments,integrations,research}. Create directories when code exists; do not add placeholder packages.
