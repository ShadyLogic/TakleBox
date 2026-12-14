# M1.5a namespaced tool registry

Status: merged and verified on PR and integrated dev CI. R01-R02 partial implementation; MCP wire discovery and execution remain separate work.

## Scope and decisions

- Split M1.5 into registry and SDK transport PRs. The registry is dependency-free, accepts normalized ToolDescriptors, and does no I/O or tool execution. M1.5 is not complete until the SDK transport and multi-page wire tests pass.
- Immutable ordered snapshots built from at most 256 descriptors. Reject duplicate server/name pairs even if their schema digests differ. Preserve original names and authoritative schemas; derive a provider-compatible alias from a sanitized human-readable prefix and a 96-bit hash of the exact server ID, original name and schema digest. Detect alias collisions explicitly rather than assuming hashes are unique. Alias changes when schema changes; unknown/stale alias or selected ref fails closed. Snapshots must be replaced on discovery changes; transport-driven invalidation and reauthorization remain future work.
- No tools are projected by default. Only exact caller-selected references are projected, and selection is not permission. resolve is a lookup, not authorization; later executor must independently verify grants and snapshot. Remote annotations do not set trusted effects.
- Initial projection accepts a flat object with primitive string/integer/number/boolean properties, valid required names, optional titles/descriptions, and additionalProperties omitted or false. Explicit open/dynamic properties and unsupported constraints/composition are rejected. Omission in source schema does not imply closed JSON Schema; later execution must reject unprojected arguments independently. Provider projection omits additionalProperties and titles, and retains the authoritative schema unchanged. No JSON Schema validation or remote calls in this slice.
- No new dependencies or changes to core contracts. No claims of security, live integration, or M1 acceptance.

## Verification

Synthetic tests cover namespaced duplicate original names, deterministic ordering, safe alias shape, forced hash collision, duplicate identity, size bound, empty/default selection, preserved authoritative schema, stale alias/ref, unsupported schema rejection. Local Ruff/mypy/pytest NOT RUN; target Python 3.12 CI required. Existing isolated SDK and package jobs remain unchanged.

## Next gates

Review exact candidate CI and merge to dev only after pass; verify integrated CI. M1.5b implements pinned MCP SDK transport, lifecycle/deadline handling and wire pagination, cycles/limits, namespace and error coverage. M1.6 bounded synthetic read-only execution and local validation; M1.7 CLI; M1.8 reviewed runtime/dev lock and branch enforcement verification.

## M1.5a integration receipt (2026-12-14)

Final PR #10 head ed62ddb276edd60ee0bd01a03022d21cf26e7bc6 passed [run 49394120320](https://github.com/ShadyLogic/TakleBox/actions/runs/49394120320): 35 tests, 61 subtests, lint, formatting, strict mypy, both audits and clean wheel install. Exact merged dev aef49f2e517ff511c867b42dbeee0419b626de72 passed [run 49394371368](https://github.com/ShadyLogic/TakleBox/actions/runs/49394371368); comparison reports no file differences. M1.5a complete; M1.5b remains open.
