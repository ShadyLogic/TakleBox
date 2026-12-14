# Runtime landscape assessment

Date: 2026-12-14. Status: documentation-based assessment and version-pinned mock spike completed; dependency audit reported no known vulnerabilities. Committed implementation lockfile and formal maintainer acceptance remain pending. This is not a security or performance benchmark.

## Evaluation method

Compare candidates with requirements R01-R20. Mandatory design constraints: one central execution boundary, independent policy and exact-action approvals, secrets absent from model context, explicit UNKNOWN outcomes and no automatic duplicate mutations, generic MCP discovery and extension seams. Documentation establishes capabilities, not conformance. A feature marked available is not evidence of TakleBox acceptance.

| Candidate | Documented useful capabilities | Gap / cost for TakleBox | Disposition |
| --- | --- | --- | --- |
| Official MCP Python SDK (MIT) | Streamable HTTP, client discovery/calls, typed results, protocol validation | Not an orchestration, policy or domain-state engine | Adopt protocol layer |
| Official Ollama Python library (MIT) | Local chat, tool proposals, asynchronous client | Must normalize response, options, model errors and usage; tool execution stays outside client | Adopt first provider adapter |
| PydanticAI (MIT) | Ollama model via compatible API, MCP toolsets, tool prefixes, deferred approval and error options | Exact approval binding, secret projection, UNKNOWN reconciliation and independent ledger still require TakleBox code; verify native Ollama options if used | Strong alternative; consider direct model adapter later |
| LangGraph (MIT) | Checkpointing, interrupts, graph and durable execution | Replay requires careful idempotency and external effect reconciliation; graph introduces extra abstraction for single serial loop | Defer until complex workflows justify it |
| Microsoft AutoGen | Multi-agent framework | Archived read-only Nov 20, 2026; not appropriate for new security-sensitive foundation | Exclude |
| Microsoft Agent Framework (Python MIT) | Ollama connector, tool approval, multi-agent workflows | Need prove independent policy, credential, result and ledger boundaries; broader feature set than initial slice | Defer |
| ollmcp (MIT) | Interactive terminal, multi-server, model configuration, tool approvals | Phase 0 showed session confusion, misread domain errors and large context; no evidence its documented interface satisfies our execution contracts | Keep as comparison/reference; no fork |
| Minimal custom core using SDKs | Explicit contracts, narrow serial loop, policy outside model | Must implement and test state, approval, budgets, recovery, sanitization and extensibility ourselves | Recommended candidate |

## Dependency and version notes

MCP SDK 2.3.0 (published 2026-10-02) and Ollama client 0.6.5 (published 2026-12-03) are observed released candidates, not asserted latest or selected pins. SDK v2 changes result/schema attribute names and validates negotiated wire shapes more strictly; do not use v1 samples indiscriminately or downgrade to hide server incompatibility. Python 3.12 compatibility, dependency closure and licenses must be checked against resolved package metadata and actual installed versions. PydanticAI and LangGraph are not proposed initial dependencies. No copied third-party code; retain license/notice obligations if later reused.

## R01-R20 coverage plan

| Requirement group | Reuse | TakleBox-owned |
| --- | --- | --- |
| R01-R02, R18 | SDK client and provider calls | Independent ports, schema registry, adapters |
| R03-R06 | JSON Schema/Pydantic validation primitives | Effective-action policy, approval digest, limits and cancellation |
| R07-R09 | Standard storage and secret backend primitives | Scoped references, redaction, durable intent, outcome classification/reconciliation |
| R10-R11 | Provider usage data when available, SQLite | Context packing, sanitized event replay and reporting |
| R12-R13 | MCP transport | Domain profile and second unrelated service |
| R14-R17 | Storage/OS primitives | Memory, isolation, concurrency, scheduling policy |
| R19-R20 | pytest, uv, GitHub Actions | Controlled fixtures, evidence, audits and review |

## M0 reproducible compatibility spike (PASS within scope)

The candidate test and workflow are described in [M0 compatibility verification](../verification/m0-sdk-compatibility.md); results and deferrals are in [M0 acceptance](../verification/m0-acceptance.md).

Use isolated Python 3.12 environment with uv; resolve candidate dependencies, record exact versions and hashes, inspect dependency licenses/advisories. Use an SDK-compatible mock Streamable HTTP server bound to loopback and a fake Ollama HTTP response fixture (no live accounts or external writes). Demonstrate discovery/pagination as supported, duplicate names across two servers, one tool proposal normalized without execution, schema-validation rejection, one allowed read-only dispatch and response, domain-error-vs-transport-result handling, timeout/cancellation, and shutdown. Test that a denied proposal never calls transport and a synthetic managed secret never reaches model/logs. Record exact command, fixture version, output, environment and SHA. This spike is evidence for selection, not full M1-M4 implementation. If resolution or execution fails, record BLOCKED/FAIL and adjust ADR with evidence rather than weakening requirements. No live GPU test needed for M0.

## Sources consulted (2026-12-14)

- https://github.com/modelcontextprotocol/python-sdk and https://py.sdk.modelcontextprotocol.io/whats-new/ ; release metadata https://pypi.org/project/mcp/
- https://github.com/ollama/ollama-python and https://docs.ollama.com/capabilities/tool-calling ; release metadata https://pypi.org/project/ollama/
- https://pydantic.dev/docs/ai/models/ollama/ ; https://pydantic.dev/docs/ai/mcp/client/ ; https://pydantic.dev/docs/ai/tools-toolsets/deferred-tools/ ; https://github.com/pydantic/pydantic-ai/blob/main/LICENSE
- https://github.com/langchain-ai/langgraph ; https://docs.langchain.com/oss/python/langgraph/interrupts ; https://github.com/langchain-ai/langgraph/blob/main/LICENSE
- https://github.com/microsoft/autogen (archive banner); https://github.com/microsoft/agent-framework ; https://learn.microsoft.com/en-us/agent-framework/integrations/by-component/model-providers/ollama ; https://github.com/microsoft/agent-framework/blob/main/python/LICENSE
- https://github.com/jonigl/mcp-client-for-ollama ; sanitized local observations in [Phase 0](../experiments/phase-0.md)

See [ADR 0002](../decisions/0002-runtime-selection.md). No comparative framework execution has occurred; revisit if the compatibility spike exposes a significant gap.
