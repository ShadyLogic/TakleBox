# M0 SDK compatibility experiment

Status: prepared; execution NOT RUN at authoring time. This is a disposable selection experiment, not production runtime code or evidence of M1-M4 completion.

## Scope and inputs

Python 3.12 on GitHub-hosted Ubuntu; MCP 2.3.0 and Ollama 0.6.5 are candidate pins from the runtime assessment. The experiment uses two SDK MCPServer instances on ephemeral loopback ports and a simulated Ollama HTTP response using HTTPX MockTransport. No GPU, actual model, Divebots identity, live credentials or external tool calls. Dependencies and audit metadata require package-index access during setup; test execution is restricted to the loopback namespace in CI.

The workflow generates a hash-pinned dependency resolution for the experiment, prints it and installed package metadata (including license metadata), audits the resolved environment, and executes the script. A generated resolution is not a reviewed repository lockfile; retain the exact resolution from the run and review licenses/advisories before selecting implementation dependencies. License metadata may be incomplete and needs human/maintainer review where applicable. The project itself has no license by maintainer decision; dependency obligations remain.

## Gate matrix

| ID | Check | Evidence |
| --- | --- | --- |
| S01 | Python and candidate SDKs install together | Hash-pinned resolution, import and version output |
| S02 | Two real Streamable HTTP endpoints discover tools | Distinct fixture servers expose same tool name; namespaced mapping distinguishes them |
| S03 | Ollama SDK returns tool proposal without dispatch | Mock transport validates request; call count unchanged |
| S04 | Invalid and denied proposals do not reach transport | JSON Schema rejection and policy refusal before call; counter unchanged |
| S05 | Authorized read-only tool executes | Verified structured response and dispatch count |
| S06 | Domain rejection separate from protocol success | Explicit status in structured result, plus SDK is_error fixture |
| S07 | Deadline and shutdown | Typed request timeout, no retry, client exits and fixture servers stop |
| S08 | Managed credential not given to model or log | Synthetic canary, projected schema, injection, sanitized result; no secret value in outbound model request or rendered result |
| S09 | Dependency and advisory review | Resolved package inventory and audit output; human review of license obligations and any findings |
| S10 | Pagination | Client drains cursor pages with cycle/size bound; SDK high-level fixtures return one page; multi-page wire behavior NOT RUN and must be tested at M1 |

All checks are selection evidence only. S08 is a narrow canary test, not a comprehensive redaction implementation. The toy policy is not production authorization. A timeout does not prove no external effect. GitHub ruleset enforcement, actual model behavior, older-protocol interoperability, broader error recovery and production isolation are not established here.

## Evidence and execution

Workflow: .github/workflows/m0-compatibility.yml. Script: experiments/m0/compatibility.py. Candidate input: experiments/m0/requirements.in. No project installation or host changes required. Record exact head SHA, run URL, resolution, inventory, actual output and per-gate PASS/FAIL/SKIPPED/BLOCKED/NOT RUN. Do not accept M0 until review and evidence are recorded (or the maintainer explicitly approves a scoped exception).

Reference API documentation: https://py.sdk.modelcontextprotocol.io/client/ ; https://py.sdk.modelcontextprotocol.io/run/asgi/ ; https://pypi.org/project/mcp/2.3.0/ ; https://pypi.org/project/ollama/0.6.5/.
