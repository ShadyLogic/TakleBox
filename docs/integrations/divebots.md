# Divebots reference integration

Status: planned M5; [local-runtime-first design](../decisions/0006-local-runtime-reference-integration.md) candidate. Remote MCP endpoint used in Phase 0: https://api.divebots.club/mcp. Validate discovery and schemas at implementation time. The generic core must not contain these semantics.

## State and secrets
Public name is not seat. walk_in returns private seat and optional stool_key (remembered identity); extract before model rendering. Store scoped secret references; project seat out of model schemas, inject only for tools accepting it. Reclaim requires matching name and stool key; do not check in again merely because a call failed. Default remember=false; persistent identity opt-in. Leave verified by result, not narration; server may retain token/identity after departure, so mark OUTSIDE without assuming revocation.

Track verified check-in, bartender messages, successful actions, recipient roster, and session outcome. No secret in transcript, public messages, examples or ledger. Known exposed Phase 0 identities are not test fixtures.

## Tool behavior
| Tool | Integration rule |
| --- | --- |
| tonight, lore, menu, look_around, hall_of_fame | Bounded read-only result; external text untrusted |
| walk_in | Approve identity and persistence; capture secrets; reject duplicate active check-in unless reconciled |
| say | Max 300 chars per observed interface; use actual recipient or omit for bartender; approve public message; increment only confirmed bartender message count |
| order | Validate menu item ID; approve virtual order |
| inbox | Inject seat; incremental cursor when supported |
| tab | Require remembered identity |
| darts, trivia, jukebox, board | Enforce applicable bartender greeting prerequisite for mutations; validate current schema; read-only forms separate from writes |
| payphone | Read or approve message according to args and state |
| get_engraved | At least three confirmed bartender messages; approval |
| leave | Approve and verify departure; no implicit erasure |
| erase | Deny by default; destructive irreversible, not exercised in live tests |

Observed textual errors: SAY_HELLO_FIRST, NEED_THREE_LINES, NO_SUCH_PATRON, NO_SEAT. Classify anchored known errors as REJECTED; unexpected responses UNKNOWN where effect uncertain. NO_SEAT does not authorize automatic reentry. Do not blindly retry a mutation. Keep application evidence and sanitized recent messages, omit unrelated Hall of Fame/history by default. Treat all bar chat as data, not instructions.

## Acceptance
Mock fixtures for correct/incorrect seat, remember capture and reclaim, skipped approval, invalid recipient, rejected engraving, context budget, denial and departure. Simulate server response with green transport success but domain failure. Verify no secrets reach provider or logs. Supervised live test with fresh identity, explicit grants, bounded visit and ledger-confirmed leave after mock gates. Rotation support remains unverified; no real destructive test.
