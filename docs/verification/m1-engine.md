# M1.6 bounded fixture orchestration

Status: candidate; local tests/lint/type checks NOT RUN. R01-R02 partial M1 implementation. Not an authorization engine or live deployment.

## Scope and decisions

- Provider-neutral loop accepts a connected transport, immutable registry, trusted fixture-only grants and caller deadline. Caller owns transport lifecycle; no ordinary YAML grant or server-provided readOnlyHint becomes authority. Exact reviewed reference selection, one granted server namespace, reject mutation/destructive descriptors even if selected. Trusted fixture grant establishes read-only classification independently of advisory annotations. Never use this prototype with real services or credentials.
- Admit at most one proposal per generation and stop at first invalid, denied or uncertain result. Multi-proposal sequencing, retries, interactive approvals and durable intent are later work. Per-run dispatch ceiling and generation count bounded by max_calls + 1; per-generation token ceiling, request deadline capped by overall deadline, approximate context bytes and rendered result limit. Full tokenizer-aware context accounting and pre-SDK inbound byte bounds remain open.
- Revalidate projected and effective schema locally for the registry's restricted primitive flat object subset, reject unprojected fields, missing required values, wrong primitive types and duplicate call IDs. No managed fields or preparation hooks yet.
- Tool errors or transport failures after entering call boundary conservatively UNKNOWN, stop without retry or further generation. Cancellation propagates; an interrupted call requires reconciliation and no report is promised. In-memory report counts dispatch attempts, not verified domain actions. Protocol success never asserts state_changed; final model text is unverified narration.
- Render only trusted explicitly selected scalar structured fields, alongside runtime status/evidence, never forward raw content blocks. This is fixture data selection, not general redaction; arbitrary selected text can contain sensitive data and is not safe for live use. No durable ledger, secrets, persistence, domain classification or recovery.

## Verification

Six synthetic engine contract tests exercise successful read and paired history, canary exclusion, denied/invalid arguments, budget/duplicate ID, ambiguous outcome and no retry, deadline/context bound and cancellation. Additional composed fixture test exercises official Ollama SDK using HTTPX MockTransport plus official MCP SDK against existing loopback HTTP fixture, registry selection, actual single wire call and paired provider history. Existing CI remains isolated and unchanged. No new dependencies or lock changes. Local execution NOT RUN; exact CI required.

## Next gates

Review and merge only after exact candidate CI. Verify integrated dev. M1.7 CLI validate/discover and safe synthetic demo entrypoint, then M1.8 remaining wire negative tests, reviewed full development lock, branch enforcement and M1 acceptance. No live inference, live tool calls or production security claim.
