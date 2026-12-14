# Interface contracts

Status: proposed v0.1; sketches are language-neutral semantics expressed in Python-like notation, not implemented APIs. All asynchronous operations accept a deadline/cancellation context. Typed records carry contract version, run ID and correlation ID.

## Provider
```python
class InferenceProvider:
    async def capabilities(self) -> ProviderCapabilities: ...
    async def generate(self, request: InferenceRequest) -> InferenceResult: ...
```
Request: ordered role messages, projected tool schemas, generation options, token budget. Result: text, ordered tool proposals (call ID, namespaced name, JSON args), finish reason, usage if available, typed error. Distinguish unsupported tool calling, truncation, timeout, transport and malformed output. Provider adapters do not execute proposals. Preserve ordering and tool call/result pairing; initially serialize calls even if provider emits multiple.

## MCP transport and registry
```python
class ToolTransport:
    async def connect(self, server: ServerConfig): ...
    async def discover(self) -> list[ToolDescriptor]: ...
    async def call(self, tool: ToolRef, args: dict) -> RawResult: ...
    async def close(self): ...
```
ToolRef = server ID + original tool name + schema digest. Descriptor includes projected and effective schemas, annotations (advisory only), effect classification and integration version. SDK handles protocol negotiation/pagination; unsupported capabilities fail visibly. On tool list change invalidate snapshot and approvals; rediscover before dispatch. MCP transport errors and domain errors are separate.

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
Policy evaluates exact action, actor, capability grants, state version, budget and effect. Returns deny/allow/approval required with reason and version. Approval records action digest, schema/config/state versions, actor, expiry and decision. Approval is single-use; resolve managed secrets after approval; verify reference version and final schema before dispatch.

State store exposes load(snapshot), append(event, expected_version), commit(event + delta, expected_version), and query by run. Atomic event/delta transaction; optimistic version conflict blocks concurrent updates. Secret store exposes scoped put/resolve/delete with versioned references; raw values never appear in ledger. Memory store exposes agent-scoped retrieve/append/delete with retention and source event IDs. Observability sink consumes sanitized events only.

## Compatibility
Version schemas and migration steps. Unknown required fields or versions fail closed. Preserve original tool names internally even if projected names are encoded for provider constraints; mapping must be collision-free. Contract tests use fake provider, SDK-compatible mock server and disposable stores. Extension conformance includes negative tests for schema changes, policy bypass, secret leakage and failure classification.
