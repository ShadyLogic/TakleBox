# M0 SDK compatibility experiment

Status: final PR #3 candidate passed within the defined mock scope and merged. See [M0 acceptance](m0-acceptance.md). This is a disposable selection experiment, not production runtime code or evidence of M1-M4 completion.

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

## First-run evidence (superseded candidate)

- Commit 58350f1d851a00a50a121703be11710f886908c9; workflow run 49379970348, job 151975651917 (2026-12-14).
- Python 3.12.16 and all 32 resolved packages installed; uv pip check passed; license metadata inventory printed. S01 installation/compatibility passed, but import failed; full S01 gate not accepted. S02-S08 and S10 NOT RUN. S09 audit skipped, license review pending.
- Root cause: MCP 2.3.0 does not export RequestTimeoutError at package root. Current unversioned client documentation differs from installed API. Use MCPError and assert the documented v2 REQUEST_TIMEOUT code; unexpected MCP errors still fail. Use an explicit Pydantic return type for the fixture's output contract and assert the synthetic canary is present in raw structured output before filtering. The audit now runs independently of probe success when dependency setup succeeds. No version downgrade or skipped assertions.
- References: https://py.sdk.modelcontextprotocol.io/es/migration/ (v2 timeout code), https://py.sdk.modelcontextprotocol.io/servers/structured-output/ (typed output). Exact tagged source was unavailable during review. Corrected candidate must be validated by CI.

## Second and final candidate evidence

- 512b174834d5a6cd8c50ca667cfb7f7ecbcf3c0a, run 49380409955: SDK imports and independent MCP discovery succeeded; provider schema equality assertion failed because Ollama's typed representation did not preserve all local JSON Schema keywords. Dependency audit passed. Corrected by explicit provider schema projection, retaining complete local validation and adding missing/extra argument rejection tests.
- 743c544c9e3003f1cd789ea481cf5910eb36a6ec, [run 49380779663](https://github.com/ShadyLogic/TakleBox/actions/runs/49380779663), job 151978540702: SUCCESS. S01-S08 passed within mock scope; S09 audit and license inventory passed; S10 single-page PASS, multi-page wire NOT RUN. See acceptance report for exact versions and scope. Merge into dev 30b6c3e7e88953cc7de10ce119ee19c22ba41891; script, workflow and requirement blob IDs match tested candidate. No post-merge workflow ran under original triggers.

## Evidence and execution

Workflow: .github/workflows/m0-compatibility.yml. Script: experiments/m0/compatibility.py. Candidate input: experiments/m0/requirements.in. No project installation or host changes required. Record exact head SHA, run URL, resolution, inventory, actual output and per-gate PASS/FAIL/SKIPPED/BLOCKED/NOT RUN. Do not accept M0 until review and evidence are recorded (or the maintainer explicitly approves a scoped exception).

Reference API documentation: https://py.sdk.modelcontextprotocol.io/client/ ; https://py.sdk.modelcontextprotocol.io/run/asgi/ ; https://pypi.org/project/mcp/2.3.0/ ; https://pypi.org/project/ollama/0.6.5/.
