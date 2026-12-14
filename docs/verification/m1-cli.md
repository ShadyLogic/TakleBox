# M1.7 command-line interface candidate

Status: candidate; local tests, lint and type checks NOT RUN. R01-R02. No live tool execution.

## Commands and decisions

- Preserve version and help. validate CONFIG reads one bounded operator-selected YAML file and reports schema validity and counts only. No network access or referenced personality file reads; valid syntax is not authorization or adapter compatibility.
- discover CONFIG --server ID selects exactly one configured server. Instantiate MCPHTTPTransport with empty allowed_calls, use configured request timeout and at most 60 seconds overall, close logical transport, build registry and emit JSON names, aliases, schema digests and advisory effect (UNKNOWN). No generation, tool calls, grants promotion or remote endpoints even if YAML allow_remote is true. Discovery contacts the selected loopback service; it is not an offline command. Only use with an authorized synthetic fixture in M1. No actual live service tested. Descriptions, raw schemas, URLs and credentials are not emitted; names remain untrusted strings encoded as JSON.
- demo accepts no config or arbitrary objective. Fixed synthetic provider and transport in memory compose the actual engine, registry, one trusted read grant and bounded single dispatch. No sockets, files, real inference or credentials. Output separates protocol evidence, dispatch attempts and unverified model text; not proof of domain effects.
- No run command, no deployment or external authorization. Exit 0 success, 1 operation failure, 2 usage error, 130 KeyboardInterrupt. Fixed sanitized diagnostics, suppress Python logging during command invocation and restore prior setting; not a full SDK secret-redaction guarantee. CLI does not implement M2/M3 policy or credentials.
- No dependency or lock changes.

## Verification

Add subprocess tests for validation and invalid-file diagnostic sanitization, required explicit server selection, unknown and remote denial, offline demo report, and actual MCP loopback discovery with no dispatch. Preserve version/help and unimplemented run rejection (argparse subcommand error wording changes). Existing isolated CI remains mandatory; local checks NOT RUN.

## Next gates

Review exact candidate CI, merge and verify integrated dev. M1.8 closes outstanding transport edge cases, development dependency lock, repository protection enforcement review and acceptance evidence. No production security, live inference or live execution claim.
