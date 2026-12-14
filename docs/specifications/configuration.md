# Configuration and extensions

Status: proposed v1; illustrative YAML, not accepted by a running parser. Unknown keys, versions, unsafe paths, invalid grants or missing secret references fail validation. No embedded tokens. Environment overrides must not weaken policy.

```yaml
version: 1
agent:
  id: honest-coward
  name: Honest Coward
  personality_file: personalities/honest-coward.md
inference:
  provider: ollama
  endpoint: http://127.0.0.1:11434
  model: huihui_ai/qwen3-abliterated:30b-a3b-instruct-2507-q3_K_M
  parameters:
    num_ctx: 32768
    temperature: 0.7
    top_p: 0.9
    repeat_penalty: 1.1
mcp_servers:
  divebots:
    transport: streamable_http
    url: https://api.divebots.club/mcp
    integration: divebots
grants:
  divebots:
    allow: [divebots_walk_in, divebots_menu, divebots_look_around, divebots_say, divebots_order, divebots_leave]
    approval: required
execution:
  max_tool_calls: 30
  max_duration_seconds: 1800
  max_consecutive_errors: 3
  max_result_bytes: 65536
memory:
  persistent: false
storage:
  backend: sqlite
logging:
  redact_credentials: true
```
These initial generation values reflect prior proposed settings, not confirmed trial parameters. No unrestricted wildcard grants. Default no servers/tools, no persistent memory, no secret-bearing logs. An operator configures a secret backend (OS keyring where available or permission-restricted local storage with documented encryption limits); reference format is versioned and scoped by agent/server/purpose. Do not treat environment variables as automatically safe from subprocesses.

## Declarative profiles
Profiles may map JSON paths to secret capture, inject references into accepted schema fields, filter projected args, classify structured or anchored textual errors, define prerequisite predicates and verified state reductions. Use a limited typed predicate vocabulary (equals, exists, count, comparisons); no eval, shell, network, arbitrary expressions or untrusted profile discovery. Profile hashes bind registry snapshots. Invalid paths or ambiguous classifications fail closed. Profile approval cannot override core policy.

## Native and programmable adapters
Generic MCP config works without a domain profile where semantics are compatible; classify unknown domain effects as uncertain. Programmable hooks are locally installed trusted code, pinned/versioned and explicitly enabled; no remote dynamic plugins. They must pass conformance tests and cannot introduce bypass paths. Multiple servers may be configured; cross-server data sharing defaults to deny and requires explicit policy.
