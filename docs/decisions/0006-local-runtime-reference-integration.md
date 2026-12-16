# ADR 0006: Local runtime first, isolated reference integration

Date: 2026-12-15. Status: ACCEPTED via PR #64, candidate CI 49660694964 and integrated CI 49660915670 PASS both jobs, zero differences. M4 closure complete. M5.1 accepted via PR #65, candidate CI 49676863770 and integrated CI 49714771143 PASS both jobs, zero differences. M5.2a feasibility investigation complete; accounting and live execution BLOCKED.

## Decision

TakleBox is a local-first, model-agnostic MCP harness. BLOCBIRD is its development and validation host, not a dedicated Divebots appliance. Local Ollama inference without cloud accounts or inference-network access is mandatory for M5. Choose models through configuration; demonstrate native tool calling with a compatible installed model, not a hard-coded model name or minimum GPU assumption. The same controlled executor, state store, policy, approval, scoped credentials and ledger must mediate real model proposals. The offline demo is not evidence of live inference.

Preserve [R01 and R13](../specifications/requirements.md): use native configuration for compatible MCP tools first, a versioned bounded declarative profile for domain facts, projections, predicates and classification second, and a narrowly scoped trusted local integration hook only when declarative rules cannot safely express the semantics. No arbitrary code, network, shell or dynamic discovery in profiles; hooks are trusted reviewed code, not sandboxed. No service-specific dependencies, strings, endpoint, imports, branches or model prompts in core. Put domain rules, tool names, prerequisites, schemas and response classifiers in the optional reference integration. Removing reference integration configuration and implementation must not break the generic harness. A new generic core capability requires a documented reusable gap, service-neutral contracts and tests, exact core diff review and no security gate weakening. M6 must prove a second unrelated MCP integration without changing core.

## Local inference and execution

Existing M1 CLI supports validate, loopback discovery and an offline demo, not a configured live run. Existing Ollama adapter lacks supported trusted complete-input accounting for ledger mode; configured num_ctx and post-generation prompt_eval_count cannot independently establish a conservative preflight bound. Do not use synthetic byte accounting for real inference or route around the ledger. Investigate the installed Ollama version, exact model digest, tokenizer/template/tool serialization and effective context window. Require defensible request-specific upper bound including framing, system content, schemas, options and output reserve; if unavailable, stop, document the gap and evaluate a supported local accounting/provider path. No unsupported numerical guess or weaker gate. Preserve exact accounted request, stale schema/state recheck, cumulative reservation, cancellation and bounded deadlines. Verify local-only inference endpoint and no cloud fallback. Model tag/digest and parameter changes require reaccounting and compatibility check.

Build on a fresh user-owned checkout, Python 3.12 and committed uv lock. No system package upgrade, service restart, firewall/driver change, existing data migration or unrelated workload modification without separate authorization. First measure existing environment and run baseline tests/demo. Use disposable synthetic MCP server and fresh state, no real credentials, then a local LLM through the existing execution path; include a successful allowed read and refused invalid/ungranted proposal, real provider tool request and durable ledger/replay equivalence, no automatic retry. Measure RAM, VRAM, context size, latency and token usage with exact model/config/fixture versions. Model output is not proof of success.

## Proposed increments and gates

| Increment | Deliverable and exit evidence |
| --- | --- |
| M5.0 | This design and M4 closure integrated, both required CI jobs PASS |
| M5.1 | [BLOCBIRD baseline](../verification/m5-blocbird-baseline.md): fresh exact accepted build, isolated locked checks, CLI validation/demo, host and installed Ollama inventory, no external MCP |
| M5.2 | Generic local-runtime composition and actual Ollama accounting/capability validation; explicit local configured run path, same ledger executor, fail-closed unsupported accounting, synthetic MCP read/refusal and replay on BLOCBIRD |
| M5.3 | Evaluate compatible installed/local models for reliable native tool calling, bounded context and resources; select model/config using recorded measurements, not source edits |
| M5.4 | Optional Divebots profile/adapter, configuration and fixtures, after M5.2/M5.3 local gates; generic capabilities only if independently justified |
| M5.5 | Composed domain, policy, credentials, injection, recovery, context and canary regressions; full public-history exposure audit and remediation review before real service/credential use |
| M5.6 | Separately authorized supervised live reference visit, verified check-in/actions/departure with fresh identity and bounded grants, sanitized receipts; formal scoped acceptance and reviewed promotion |

Split independent risk boundaries as needed, keep both exact CI jobs and integrated receipts. Model weights or dependencies acquired only with authorization; no fixed model selection in this decision. Hardware utilization is measured, not assumed; acceleration preferred when available, no performance target without evidence. M5 is supervised development, not unattended or production deployment (M8), persistent identity (M7), concurrency or scheduling. No direct changes to live host infrastructure or service, no external writes/real credentials until explicit operator approval and prerequisite gates. Existing E-M1-01 remains procedural; no new exception. No license, visibility, billing or settings changes.

## M5.2 operator usability gates (proposed)

| Increment | Required evidence |
| --- | --- |
| M5.2a | [Accounting feasibility](../verification/m5-accounting-feasibility.md): version-pinned complete pre-truncation bound, effective context, exact request/runner identity, isolated local-only endpoint plan. No generation or execution enabled by feasibility receipt. Implement and test only a reviewed supported mechanism; unsupported remains fail closed. |
| M5.2b | Configuration-driven supervised CLI, explicit literal loopback provider and one disposable synthetic MCP target, validated config and policy, exact discovered schema, same executor/ledger, bounded interactive effective-action review, absent/expired approval denial and freshness checks. |
| M5.2c | Scoped read-only ledger inspection/export and offline replay; explicit recovery and reviewed reconciliation CLI, serial ownership, pending/UNKNOWN retained, no retry, fixed diagnostics. |
| M5.2d | Credential lifecycle and authorized recovery design and tests: no plaintext store, no rebinding or recapture on restart without explicit reviewed evidence, missing/stale reference denied; first synthetic session credential-free. Durable backend or domain recovery mechanism separately reviewed before real credentials; full persistent identity remains M7. |
| M5.2e | Complete real local model session on isolated endpoint through existing ledger executor; one allowed synthetic read and a refused invalid/ungranted proposal with no dispatch, actual native tool calls, bounded approval, replay and durable evidence equivalence, resource measurement. |

M5.2a is first priority. Independent CLI/inspection work may proceed after the feasibility decision but may not enable live execution before all relevant gates. No Divebots-specific implementation before M5.2/M5.3 PASS. No new provider substitution for mandatory Ollama without explicit maintainer decision. No new dependencies, source build, patch to Ollama, model download, shared daemon changes or host privilege changes authorized by this documentation.

M5.2a source inspection identifies a candidate same-runner prepare/consume path but no supported complete accounting API. See [feasibility receipt](../verification/m5-accounting-feasibility.md) and [ADR 0007](0007-prepared-local-inference.md) proposal. Investigation completion is not accounting acceptance. Keep the existing unsupported result and mandatory Ollama gate. No provider fork, external engagement, source build, model load or dependency change authorized. Design review and independent offline operator surfaces can proceed without weakening R10.
