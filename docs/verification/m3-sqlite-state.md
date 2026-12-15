# M3.3b SQLite durable state and intent

Date: 2026-12-15. Status: merged and verified via PR #35; R08/R09 partial.

Baseline bc89233fc776fd4a48c939dbeccfbd6595601cec, [CI 49588745765](https://github.com/ShadyLogic/TakleBox/actions/runs/49588745765) PASS; [M3.3a receipt](m3-state-contracts.md) records exact candidate and integration.

## Adapter

SQLiteStateStore implements the synchronous serial StateStore port outside core, using Python sqlite3 only. Trusted caller supplies a dedicated local Path; no model-controlled paths, remote databases or secret values. Schema version 1, STRICT tables (SQLite 3.37+), exact expected schema, quick_check and foreign_key_check at open; existing unrecognized/empty/corrupt files fail closed, not reinitialized. Explicit fixed-field JSON codec for typed snapshots, intent, terminal and deltas; cap 1 MiB canonical ASCII per record; no generic object serialization or raw model/tool text. Metadata identities and fact names must remain trusted and sanitized; not a general-purpose secret scanner. Monotonic deadlines are historical correlation metadata on reopen, not renewed authority. UTC timestamps and action sequence retained.

Rollback journal DELETE, synchronous FULL, foreign keys ON, 250 ms busy timeout, BEGIN IMMEDIATE transactions. begin checks expected state version, blocks pending or UNKNOWN scope, persists intent with unique run/action and run/call identities and one unresolved scope enforced by partial unique index. commit requires exact stored pending intent, applies core verified-only transition, writes terminal/delta and versioned snapshot in one transaction with conditional updates. Any failed write rolls back both. read_terminal exposes typed terminal evidence; unresolved returns pending and UNKNOWN intents even after reopen. A terminal UNKNOWN remains blocked; no automatic retry or clearing. The row sequence orders intents, not a full append-only event stream. M3.5 will add explicit reconciliation and crash recovery, M4 full ledger/replay. No dispatch path or live tool access added.

Limits: serialized records contain only trusted metadata and typed facts/references, not secret values. SQLite durability depends on filesystem/OS/hardware, and no crash kill or power-loss guarantee is claimed. One trusted serial writer, no multi-process orchestration, tamper-proof claim or production vault. Physical integrity and typed decoding checks do not prove historical data authenticity. Executor must construct intent from verified state and enforce live approval/current references before dispatch; adapter does not independently authorize. Corrupted payloads fail when read. Full database and journal canary scans and subprocess crash tests remain later increments. Existing M2 engine unchanged.

| Gate | Expected evidence | Status |
| --- | --- | --- |
| Persistence | Close/reopen pending intent and committed state/terminal with provenance | PASS |
| Guards | Duplicate action/call, stale version, pending/UNKNOWN block, independent scopes | PASS |
| Atomicity | Inject second write failure and prove terminal/state rollback and pending preservation | PASS |
| Failure handling | Lock contention, unknown schema, invalid file and malformed record rejection | PASS |
| Regression | Both unchanged locked CI jobs, prior tests | PASS |

GitHub-hosted Ubuntu, Python 3.12, uv 0.10.0, committed lock. New tests use temporary directories and synthetic metadata only. Static review and line length checks; local locked execution NOT RUN. No dependency, workflow or settings changes.

## Final M3.3b receipt

PR #35 head 433d1154af145a4db43bfc48f118c6d164e6efa0 [CI 49594264042](https://github.com/ShadyLogic/TakleBox/actions/runs/49594264042) PASS; integrated dev d3e79f89ae4993f32d171a7b8ef79994cd0f7821 [CI 49594646019](https://github.com/ShadyLogic/TakleBox/actions/runs/49594646019) PASS. Both jobs, zero file differences; 141 tests/323 subtests, strict mypy 43 files, Ruff and both audits PASS. Original head 8146990a1755ac868c5cbef0f366524edeaa9b3a failed format only; corrected before merge. Synthetic scope only.
