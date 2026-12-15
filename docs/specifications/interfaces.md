# Interface contracts

Status: M1.2 candidate implements initial v1 Python value contracts in src/taklebox/core/contracts.py and async structural ports in src/taklebox/core/ports.py. Remaining integration, policy and storage sketches below are proposed, not implemented APIs. OperationContext carries version, run ID, correlation ID and an absolute monotonic deadline. Adapters must enforce deadlines and propagate task cancellation; value objects alone do not implement enforcement. See [M1 core contracts](../verification/m1-core-contracts.md).

## Provider
```python
class InferenceProvider:
    async def capabilities(self, context: OperationContext) -> ProviderCapabilities: ...
    async def generate(self, request: InferenceRequest) -> InferenceResult: ...
```
Request: ordered role messages, projected tool schemas, generation options, token budget. Result: text, ordered tool proposals (call ID, provider alias, JSON args), finish reason, usage if available, typed error. Incomplete or errored generations cannot carry actionable proposals. Runtime-owned call IDs must be unique within a request history. Provider aliases are untrusted and resolved by a future registry; collisions are rejected in the request. Distinguish unsupported tool calling, truncation, timeout, transport and malformed output. Provider adapters do not execute proposals. Preserve ordering and tool call/result pairing; initially serialize calls even if provider emits multiple.

M1.4 implements an initial Ollama adapter behind this port. It accepts only literal loopback origins, queries model-reported tools capability before tool-enabled generation, converts explicitly reduced flat object schemas, pairs tool results by historical call ID, uses caller deadline and token ceiling, propagates cancellation, and rejects malformed or unsupported results. No direct dispatch. Capability queries can raise a sanitized typed provider failure; generation returns a typed failure result. See [adapter verification](../verification/m1-ollama.md). Provider context window is the configured num_ctx, not independently measured capacity.

## MCP transport and registry
```python
class ToolTransport:
    async def connect(self, context: OperationContext) -> None: ...
    async def discover(self, context: OperationContext) -> tuple[ToolDescriptor, ...]: ...
    async def call(self, tool: ToolRef, arguments: JsonObject,
                   context: OperationContext) -> RawToolResult: ...
    async def close(self, context: OperationContext) -> None: ...
```
ToolRef = server ID + original tool name + SHA-256 fingerprint of canonical effective input schema. Transport instances are bound to one configured server by the future adapter factory, not model arguments. ToolDescriptor carries the effective schema, advisory annotations and effect defaulting to UNKNOWN. ProjectedTool separately carries the alias and provider-facing schema. JSON snapshots use sorted-key compact finite JSON and return detached copies; this is a local versioned fingerprint, not RFC 8785 canonicalization or a signature. M1.5a implements immutable ToolRegistry snapshots, deterministic provider-compatible aliases derived from server/name/schema digest, explicit selected-ref projection and rejection of collisions or stale refs. A changed schema produces a different alias; snapshot replacement on remote notifications, integration version binding and exact-action policy arrive later. A lookup or projection is not authorization. See [registry verification](../verification/m1-registry.md). RawToolResult is untrusted content, not an execution outcome or a model-ready message. Neither provider nor transport port grants authorization. M1.5b candidate uses pinned MCP SDK 2.3.0 legacy handshake sessions and an explicitly configured HTTPX2 client. A logical connect probes capabilities; discovery and call each open and close their own session, bounded by caller deadline. No persistent session semantics in M1. Pagination is bounded and rejects repeated cursors and duplicate names. Calls require an explicit trusted local allowlist and previously discovered exact reference; rediscover in the call session and reject a changed snapshot. Use lower-level session.call_tool rather than automatic relist/retry in high-level client.call_tool. TransportFailure reports whether a call may have dispatched; no outcome classification or permission grant. Cancellation propagates. See [M1 MCP transport](../verification/m1-mcp-transport.md). Unsupported capabilities fail visibly. On tool list change invalidate snapshot and approvals; rediscover before dispatch. MCP transport errors and domain errors are separate.

M2.1 introduced a shared bounded flat-object schema parser for registry projection and independent projected/effective argument validation. See [M2.1 verification](../verification/m2-validation.md) for the closed local subset, caps and limits. Unsupported schemas fail closed; this does not authorize execution.

## Integration
```python
class Integration:
    def project(self, descriptor, state_view) -> ProjectedTool: ...
    def prepare(self, proposal, state_view) -> EffectiveAction: ...
    def classify(self, raw_result, action) -> ClassifiedResult: ...
    def reduce(self, state_view, classified_result) -> StateDelta: ...
    def render(self, classified_result, budget) -> ModelResult: ...
```
Hooks should be deterministic, side-effect-free with no tool dispatch; external I/O belongs to executor. State view has no secret values. prepare may add secret references only, never values. classify must distinguish domain errors from transport success; generic adapter reports evidence level. reduce operates only on verified outcomes, produces explicit deltas and cannot mutate grants. render receives sanitized results, not raw credentials. Secret capture occurs in a trusted extraction step before rendering. Hook errors stop or mark UNKNOWN as appropriate, never authorize fallback dispatch.

## Policy, approval, storage

M2.2 implements frozen run-scoped action and grant identities and independent local policy evaluation in core/policy.py. See [M2.2 verification](../verification/m2-policy.md). Policy decisions are not dispatch authority by themselves; executor composition remains pending. M2.3 adds run-local single-use approval records and consumption against current policy, using monotonic expiry and bounded retention. See [M2.3 verification](../verification/m2-approval.md). M2.4 provides run-owned budget reservations and terminal guards with injected monotonic time; see [M2.4 verification](../verification/m2-budget.md). M2.5 composes these contracts in a single synthetic engine; see [M2.5 verification](../verification/m2-controlled-execution.md).
Policy evaluates exact action, actor, capability grants, state version, budget and effect. Returns deny/allow/approval required with reason and version. Approval records action digest, schema/config/state versions, actor, expiry and decision. Approval is single-use; resolve managed secrets after approval; verify reference version and final schema before dispatch.

[ADR 0004](../decisions/0004-credentials-state.md) is accepted. M3.1 defines SecretScope, SecretRef and ManagedProjection in core/credentials.py; see [M3.1 verification](../verification/m3-references.md). M3.2a adds the synchronous serial SecretStore protocol and SecretValue in core/secret_store.py, with a separate synthetic InMemorySecretStore adapter; see [store verification](../verification/m3-secret-store.md). M3.2b adds exact managed field grants and reference-bearing action digest v2, store-current metadata rechecks at preparation, policy evaluation and approval consumption. All managed grants require approval; the M2 executor excludes managed grants until M3.4. See [reference approvals](../verification/m3-reference-approval.md). M3.2c candidate adds core/capture.py: trusted one-field capture plan, bounded typed result projection with known-value echo rejection, and pending capture staging; see [capture verification](../verification/m3-capture.md). Durable state/intent and credential executor integration remain proposed. Pending capture is not a committed state reference; the future executor must gate use on verified committed state. State store exposes load(snapshot), append(event, expected_version), commit(event + delta, expected_version), and query by run. Atomic event/delta transaction; optimistic version conflict blocks concurrent updates. Secret store exposes scoped put/resolve/delete with versioned references; raw values never appear in ledger. Memory store exposes agent-scoped retrieve/append/delete with retention and source event IDs. Observability sink consumes sanitized events only.

## Compatibility
Version schemas and migration steps. Unknown required fields or versions fail closed. Preserve original tool names internally even if projected names are encoded for provider constraints; mapping must be collision-free. Contract tests use fake provider, SDK-compatible mock server and disposable stores. Extension conformance includes negative tests for schema changes, policy bypass, secret leakage and failure classification.
