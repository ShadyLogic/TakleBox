# M1.2 core contracts

Status: merged and verified on PR and exact integrated dev CI. Requirement focus R01-R02; this slice supplies value contracts, not the runtime or authorization engine.

## Decisions

- Standard-library frozen dataclasses, enums, typed recursive JSON aliases and structural async Protocols. No SDK types or imports, no new dependency, unchanged project lock. Provider and transport implementations will depend inward on these ports. Storage/policy/integration contracts remain future work rather than empty abstractions.
- OperationContext carries contract version 1, run and correlation IDs, and positive finite monotonic deadline. Deadline/cancellation enforcement is a future adapter/loop responsibility, not performed by the value type.
- ToolRef binds server ID, original tool name and effective schema fingerprint. JSON objects are compact sorted-key immutable snapshots with detached copies; duplicate keys, nonobjects and nonfinite values are rejected. This fingerprint is local/versioned, not a signature. Full JSON Schema validation and registry alias resolution are future work.
- ToolDescriptor and ProjectedTool are separate; untrusted annotations do not grant read-only effects. ToolProposal holds untrusted alias/args, never permission. Runtime must assign or normalize unique call IDs and preserve result pairing. Request rejects ambiguous aliases and incomplete/out-of-order tool history.
- Provider finishes distinguish normal completion, complete proposals, length and typed failure; partial or failed generations cannot carry actionable proposals. Optional usage/context capability is explicitly unknown when absent.
- RawToolResult is distinct from ExecutionOutcome. Protocol-only success cannot assert domain state change; UNKNOWN cannot assert effect or no effect; local refusal cannot claim remote evidence. No dispatch, recovery or ledger implementation is included.
- Payloads are excluded from default dataclass repr for basic accidental-log reduction. This is not redaction or secret storage; serialization and arbitrary strings can still disclose sensitive data. Untrusted provider/transport inputs must be validated at adapters, with policy independently enforced before dispatch.

## Verification

Local isolated source workspace using Python 3.13.5 and pytest 9.0.2: compileall PASS; 8 contract tests and 21 subtests PASS. Tests cover immutable JSON/digest, contract version/deadline shape, namespaced identity, schema binding, advisory effect defaults, proposal/result pairing, alias collisions, typed error and evidence invariants, repr canary, independent fake provider and transport. No live services, network or credentials. Offline Ruff/mypy were unavailable in cache; those checks and Python 3.12 remain NOT RUN locally. Exact candidate CI must pass both existing jobs; the existing three CLI tests remain unchanged. No M1 exit claim.

## Follow-ups

M1.3 validated configuration and explicit grants; M1.4 provider adapter with bounded request options and normalized errors; M1.5 generic transport/registry including multi-page wire tests; M1.6 bounded mock read-only orchestration; M1.7 CLI; M1.8 full lock and verification. M2+ implement policy, approvals, secret storage, context budgeting and ledger per roadmap. Do not expose live actions merely because ports exist.

## M1.2 integration receipt (2026-12-14)

Initial candidate 33e2694c08f7bc938a0d675c0b42d07156e6e209 failed Ruff formatting; validation expressions simplified without relaxing invariants. Final PR #7 head a3fa50577333591326d6fd409e636cad13c8d0f0 passed [run 49389550282](https://github.com/ShadyLogic/TakleBox/actions/runs/49389550282), including 11 tests and 21 subtests, Ruff, mypy, package and isolated SDK/audit jobs. Exact merged dev 4fea113d90ef99f54454333a6f8d240c540704b5 passed [run 49390020624](https://github.com/ShadyLogic/TakleBox/actions/runs/49390020624). M1.2 complete; no live execution or M1 acceptance claim.
