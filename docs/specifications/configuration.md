# Configuration and extensions

Status: M1.3 candidate implements the strict version 1 YAML configuration API in src/taklebox/config.py. The previous illustrative live Divebots config is a future extension, not accepted by this parser. See [synthetic configuration](../../examples/agent.yaml) and [verification](../verification/m1-configuration.md).

## Supported initial schema

- Required: version (integer 1), agent (id/name, optional inline personality or personality_file), inference (provider, endpoint, model).
- Optional: inference.parameters with bounded num_ctx, temperature, top_p, repeat_penalty; inference.allow_remote (false by default); mcp_servers (named Streamable HTTP servers), grants (exact per-server tool names), execution (bounded call/time/error/result/token limits). No servers and no grants by default.
- Endpoint parsing permits literal 127.0.0.1 or ::1 over HTTP/HTTPS; all other endpoints require HTTPS and explicit allow_remote: true. Userinfo, query and fragment prohibited. This is syntax validation, not network authorization or SSRF/redirect/DNS protection. Adapters must enforce configured destinations and independent policy; remote execution is out of M1 scope.
- Approval defaults to required; read_only is an operator preference only for independently verified read-only effects, not permission or effect classification. Unknown or ungranted actions remain denied; M2 implements actual enforcement.
- personality_file must be relative Markdown without parent traversal, backslash or drive prefix. No referenced file is opened by this parser; containment, symlink checks and size-limited reading are future CLI responsibilities.
- No embedded credential fields, environment interpolation, stdio executables, plugin loading, persistent memory or storage/logging overrides. Unsupported fields fail closed; secret references/backend configuration are deferred to M3. Arbitrary text can still contain secrets; do not place them in any YAML field, URL path or personality.
- Parsing uses PyYAML SafeLoader with bounded bytes (65536), events (4096) and nesting (16), one document, no anchors/aliases, duplicate or non-string mapping keys. YAML 1.1 implicit scalar typing applies; quote ambiguous strings. Unknown keys and versions, wrong types, nonfinite/out-of-range options and dangling or wildcard grants fail. Parser returns frozen data records and sanitized error messages. These objects are not authorization tokens.
- No network I/O, inference, tool execution, file expansion, or environment substitution during parsing. M1.7 CLI candidate adds offline validate and a fixed offline demo, plus explicit discovery of one configured loopback server. No personality file is read, no configuration grant is promoted into execution authority, and no live run command is enabled.

The example is exclusively synthetic. Provider-specific validation stays in configuration and adapter modules, not core contracts. New providers require supported configuration validation and a tested adapter; no arbitrary dynamic import.

## Declarative profiles
Profiles may map JSON paths to secret capture, inject references into accepted schema fields, filter projected args, classify structured or anchored textual errors, define prerequisite predicates and verified state reductions. Use a limited typed predicate vocabulary (equals, exists, count, comparisons); no eval, shell, network, arbitrary expressions or untrusted profile discovery. Profile hashes bind registry snapshots. Invalid paths or ambiguous classifications fail closed. Profile approval cannot override core policy.

## Native and programmable adapters
Generic MCP config works without a domain profile where semantics are compatible; classify unknown domain effects as uncertain. Programmable hooks are locally installed trusted code, pinned/versioned and explicitly enabled; no remote dynamic plugins. They must pass conformance tests and cannot introduce bypass paths. Multiple servers may be configured; cross-server data sharing defaults to deny and requires explicit policy.


## M5 design candidate

See [ADR 0006](../decisions/0006-local-runtime-reference-integration.md). Prefer native configuration, then declarative profiles, then explicit trusted local hooks. Model choice and local endpoint are configuration, never core constants. Unsupported schemas, profiles or accounting fail closed. Parser and CLI extensions require versioned reviewed contracts and conformance tests; this design alone adds no accepted fields or executable command.
