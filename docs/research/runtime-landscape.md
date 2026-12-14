# Existing runtime evaluation

Status: evaluation plan, not completed research or a build-vs-buy decision. M0 review must assess current maintained versions, licensing, security model and actual contract support before implementation.

## Candidates to investigate
- ollmcp (jonigl/mcp-client-for-ollama): already used for Phase 0; assess extension hooks, result normalization, credential state, approval binding and context management.
- Official MCP Python SDK: preferred protocol layer, not a complete agent runtime; verify supported transports, auth, negotiation, cancellation and dependency compatibility.
- LangGraph, PydanticAI, AutoGen or comparable maintained orchestration libraries: assess whether their current APIs provide reusable state/graph, tool and provider boundaries without weakening central policy.
- Minimal custom orchestration over official SDK and provider adapters: compare engineering/maintenance cost against reuse.

No compatibility, license or security claims are made about these candidates until source/docs and pinned versions are checked.

## Evaluation rubric
Score each candidate against R01-R20: local Ollama support, generic MCP discovery, multiple servers, schema projection, scoped credential injection, exact-action approvals, domain failure classification, crash/UNKNOWN recovery, context limits, ledger/replay, isolation, extension contracts, dependency footprint, licenses and maintenance. Weight policy and credential boundaries as mandatory; a candidate failing either cannot be used as an unchecked execution engine. Record source links, versions, test results, gaps, adaptation cost and license obligations.

## Exit
Select reuse, wrapper or minimal custom core in an ADR with reproducible small mock experiment and explicit tradeoffs. Do not build duplicate functionality merely for project ownership. Keep core interfaces independent so the decision can be revisited.
