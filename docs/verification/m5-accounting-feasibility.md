# M5.2a accounting feasibility mission

Status: INVESTIGATION COMPLETE per operator-supplied report, 2026-12-16 UTC. M5.1 accepted. Trusted accounting and M5.2 execution BLOCKED. E1-E5 NOT RUN. Read ADR 0006, [baseline receipt](m5-blocbird-baseline.md), [M4 input accounting](m4-input-accounting.md), existing Ollama adapter and executor. Do not repeat full baseline. After maintainer acceptance and integrated checks, use Codex on BLOCBIRD for the following read-only investigation. No runtime code or host changes authorized by this mission.

## Feasibility questions

- Existing Ollama adapter account_input returns None; its generate path builds SDK messages/tools/options, including num_predict, then chat. Trace the exact locked SDK serialization and installed daemon source (version/build provenance). Identify any supported non-generating preflight that uses the same complete renderer and tokenizer, before history truncation, with actual effective runner context and identity. Distinguish documented API from internal/debug routes. The operator baseline reports no documented token-count-only chat route in the inspected version, and a render-only debug route with potential truncation; do not interpret those observations as a proven counting path.
- Compare a same-runner preflight, a version-pinned local paired renderer/tokenizer with proof of conservative parity, and a separately reviewed provider alternative such as llama.cpp. Specify exact version/model digest, template/backend, tool serialization, special tokens, request options, effective context and output reserve; account for hidden framing and changes, no silent truncation. An alternative provider is a feasibility comparison only, not an approved replacement for mandatory Ollama. An upstream extension or pinned fork requires explicit decision and security/dependency review. Do not implement an approximate count or a speculative patch.
- Propose a temporary user-owned Ollama endpoint in a verified loopback-only network namespace, cloud explicitly disabled and no external egress, separate writable model directory and runtime data on the mounted drive. Explain read-only access or verified copying of installed weights without touching shared model storage; verify permissions, mounts, resource headroom and cleanup plan. No starting/stopping daemons or loading models in this read-only mission. No sudo, downloads, new dependencies, model pulls, shared-service changes or new host configuration. If prerequisites require any of these, report BLOCKED with a specific authorization request.
- Define reproducible tests for exact-fit and one-token overflow, Unicode, full tool schemas and historical tool pairs, options/template/model changes, identity or runner drift between accounting and generation, cumulative reservation, cancellation/deadline and malformed/missing evidence. Include generation refusal when accounting unavailable. Post-generation counts are useful diagnostic cross-checks only; not preflight evidence. Empirical agreement on samples alone does not prove a bound. Explain how to bind the actual subsequent request to the accounting evidence without races or trusting the model.
- Return an evidence matrix for each mechanism: source/version, supported interface, completeness and truncation behavior, identity/window guarantees, missing evidence, implementation/dependency implications, proposed isolated experiment and PASS/BLOCKED/NOT RUN. Recommend the smallest defensible path or state no viable mechanism established. Keep raw model templates, installed manifest digests, host paths and inventory local; publish only a reviewed sanitized summary.

## Exit and authorization

Feasibility receipt is not permission to generate or execute. Maintainer separately reviews experiment plan and authorizes any dedicated local daemon/model load or dependency change. Require actual pre-generation accounting and isolated local endpoint verified before ledger-enabled generation; retain original R10 contract and full CI. If no supported path, live execution remains BLOCKED; do not substitute configured num_ctx, manifest context, byte estimates, post-generation usage, a scripted provider or bypass path. Configuration-driven CLI, approvals, ledger inspection/recovery and credential lifecycle follow ADR 0006. No external MCP or Divebots implementation.

## Sanitized feasibility receipt

Source: operator-supplied M5.2a report; exact integrated dev a73d5e40e19da9b545ee4d38a28e88a1ea0bb740, tree d3f3f6f71d6e6a3fa1607fd1e2a1aed3a21b867a, [CI 49714771143](https://github.com/ShadyLogic/TakleBox/actions/runs/49714771143) PASS both jobs. Repository refs rechecked; main unchanged. No independent host probe or upstream source revalidation claimed. Retain artifact fingerprints, local model digests, raw templates, resource samples and paths privately. No repeat baseline tests, runtime edits, downloads, model loads, service changes or GitHub writes by the host assessment.

| Observation | Result |
| --- | --- |
| Locked SDK serialization | PASS for offline wire probe, not token count; local call IDs and empty message fields can disappear in SDK encoding. Bind semantic request as well as actual body. |
| Installed candidate model | PASS artifact integrity only; Go template and embedded GGUF template differ; mode, actual slot window and native tool behavior unverified. |
| Ollama 0.40.21 public API | BLOCKED: inspected source has no complete pre-truncation chat count and atomic generation binding; installed binary to exact source attestation also BLOCKED. |
| Debug render | BLOCKED: may trim before returning and does not establish final tokens or capacity; unknown flags may permit generation. Do not probe shared daemon. |
| Internal llama.cpp b12973 count route | PASS source finding only, native chat parser/tokenizer shared; not an exposed supported Ollama API. Rendered completion path differs. Separate count and generation leave runner and rendering races. |
| Paired tokenizer/renderer | BLOCKED: exact parity and atomic identity/window proof absent. Empirical match insufficient. |
| Dedicated endpoint prerequisites | PASS for verified rootless namespace and storage probes only; actual daemon/cloud-disabled endpoint NOT RUN. Shared daemon unchanged. |
| Same-runner extension | Candidate for design review only; no implementation or E1-E4 tests. |
| Separate llama.cpp provider | Comparison only, no approved substitution or live experiment. |
| Live inference and MCP session | NOT RUN / BLOCKED. |

Source leads in operator report: [Ollama reference source](https://github.com/ollama/ollama/tree/e0e730131950d51c7a75b4381237212d9d1652e1), [prompt construction](https://github.com/ollama/ollama/blob/e0e730131950d51c7a75b4381237212d9d1652e1/server/prompt.go), [runner API](https://github.com/ggml-org/llama.cpp/blob/59b716523f1ba73be12a9f0f51eb4c072b7fa523/tools/server/README.md). These identify candidate paths, not proof that installed binaries match or that accounting is supported. No R10 exception. See [proposed design review](../decisions/0007-prepared-local-inference.md).

## Subsequent maintainer decision

The historical investigation above preceded [ADR 0008](../decisions/0008-qualified-local-inference.md). The mandatory Ollama requirement is superseded; standalone llama.cpp is approved for restricted feasibility investigation only. Unsupported Ollama accounting remains fail closed. No E2-E5 result or live authorization is implied.
