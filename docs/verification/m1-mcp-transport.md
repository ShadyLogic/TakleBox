# M1.5b MCP transport candidate

Status: merged and verified on PR and exact integrated dev CI. R01-R02. No live servers or production security claim.

## Design

- Official MCP SDK 2.3.0 and HTTPX2 2.18.1, versions observed in the M0 SDK regression inventory. HTTPX2 is the SDK's transport HTTP implementation; it is distinct from the existing HTTPX dependency used for Ollama. Source reviewed at https://github.com/modelcontextprotocol/python-sdk/tree/v2.3.0/src/mcp/client.
- Restrict to literal loopback configured endpoints; disable environment proxies and automatic HTTP client redirects, guard exact request URL/method and strip credential/cookie headers. The SDK can implement its own redirect behavior; request guard rejects destination drift. No remote transport/auth, stdio, extensions or live tool calls.
- Logical connect checks tools capability, then closes SDK session. Discovery and call each open and close their own fresh legacy-handshake SDK session with bounded caller deadline. No persistent server session/modern protocol acceptance; session continuity, notification-driven invalidation and full negotiation coverage remain future work. Serial per instance; cancellation propagates. No context manager carried across tasks.
- Discovery follows explicit cursors, bounded to 20 pages and 256 descriptors; rejects cycles, duplicates and oversized/empty cursors. Preserve effective schema and advisory annotations, effect UNKNOWN. Registry handles alias collision and projection. Partial discovery is never published.
- Tool calls require prior snapshot and explicit operator-provided names (empty by default), match server and exact ref, refresh discovery in call session and reject any changed descriptor. Use client.session.call_tool rather than high-level automatic retry/relist API. No automatic application retry in adapter. Caller must independently authorize and validate arguments; transport is not an execution policy. Failed calls clear snapshot; may_have_dispatched is conservative and never proves an effect or no effect. Cancellation during dispatch must be treated as uncertain by future executor. TOCTOU and server dishonesty remain possible. Raw result is not verified success or model-ready data.
- Bound normalized result bytes and SSE event size; JSON responses can be allocated by SDK before the normalized limit. Full inbound byte bounds, redaction, durable intent, policy and verified state are later work. SDK diagnostic logging itself is not proven safe with live secrets.

## Tests and CI

Real loopback HTTP synthetic JSON-RPC fixture exercising the SDK wire path, no actual service. Candidate tests cover two-page cursors, namespaced identities, explicit call allowlist, original tool name, protocol tool error, result byte limit with ambiguous dispatch, stale schema rejection before call, cursor cycle, duplicate name, page limit, expiry, close and remote rejection. Actual pinned SDK interoperability and tests are NOT RUN until CI. In-flight timeout/cancellation, redirect rejection and separate real server endpoints require further fixture coverage before M1 exit.

New pins require expanded uv.lock. Retain prior lock deliberately until the CI generator emits a TOML-validated lock and SHA-256. Review package graph and checksum, commit actual generated lock, then rerun all existing independent checks and new wire suite. No unlocked installs or handwritten hashes. CI runs tests in restricted loopback-only namespace, inventories dependency metadata and audits locked runtime, verifies wheel import.

## Next gates

Verify actual lock and exact candidate CI. Review and merge, verify integrated dev. M1.6 implements bounded synthetic read-only orchestration and local argument validation; M1.7 CLI; M1.8 final verification including dependency/dev lock and branch enforcement. No M1.5b acceptance until wire tests pass.

## M1.5b integration receipt (2026-12-14)

Initial run 49395053817 generated the expanded 36-entry lock (446 artifact hashes); extracted bytes matched runner SHA-256 9a8d097881feb0dbc6542d9f53077472463386d32f53cca1782816443b600537, committed db6800b4. Run 49395307974 passed locked installation and audits but failed syntax/import due to a stray closing brace; fixed syntax and fixture formatting. Final head 2ba92a30514d5fe0bc61620cb29cb37c3ba87b61 passed [run 49395651551](https://github.com/ShadyLogic/TakleBox/actions/runs/49395651551): 40 tests, 64 subtests, lint, strict typing, locked audit, wheel verification and SDK regression. Exact integrated dev 6efdc09bbb2424a4099aee81f8b848a5d0f3f82a passed [run 49395885411](https://github.com/ShadyLogic/TakleBox/actions/runs/49395885411); comparison reports no changed files. Linux installed metadata includes MIT, MIT-0, BSD-3-Clause, Apache-2.0, MPL-2.0 and PSF-2.0; both audits report no known vulnerabilities. Platform-specific uninstalled dependency metadata and full redistribution review remain open. M1.5b complete within tested scope; in-flight cancellation/timeout, redirects and distinct endpoint tests remain M1 acceptance follow-ups.
