# M4.2a1 SQLite v3 schema and migration

Status: CANDIDATE, locked CI NOT RUN at authoring. Base dev f31578155f107af702f3c7de58d7da821cad978a; [M4.1b verification](m4-ledger-lifecycle.md) PASS.

R08/R09, T05/T06/T10. Extend the existing SQLiteStateStore, not a second database. Version 3 retains exact v2 state, intent and reconciliation schema and adds strict ledger_runs (exact scope/run identity, globally unique run ID, baseline version and bounded encoded snapshot) and ledger_events (scope/run foreign key, unique sequence 1..16384, bounded 65536-character payload). Codec canonical ASCII makes byte and character lengths equal on validated writes. Database constraints alone do not validate typed payloads or causal links. No public ledger write/query methods yet. Do not insert arbitrary records using SQL; test-only SQL probes structural constraints with deliberately opaque dummy rows.

Fresh creation validates the complete schema inside the transaction. Exact v1-to-v2-to-v3 and v2-to-v3 migration execute in one BEGIN IMMEDIATE transaction, with schema and integrity checks before/after. Existing DELETE journal, FULL sync, foreign keys and serial ownership preserved. Unknown or malformed schema fails closed; no in-place downgrade. Original rows/payloads unchanged, ledger tables empty after migration: historical M3 evidence is not reconstructed as complete ledger history. Existing StateStore behavior remains compatible, including pending/UNKNOWN and reconciliation. Older binaries reject version 3. Back up before opening a real DB with the new binary; no real database migration authorized.

Tests extend the existing v1 pending/recovery fixture, preserve exact v2 raw state/action/reconciliation rows plus typed readback, reject unsupported/malformed schema, inject post-DDL validation failure from v1 and v2 and prove full rollback, check fresh schema foreign key/uniqueness/sequence constraints. Existing M3 tests continue using the same StateStore. Local locked Ruff/mypy/tests NOT RUN; hosted locked CI authoritative.

Decision: split M4.2a into schema/migration first and bounded append/query second. Schema alone is not a working ledger; validated run admission, baseline verification, event payload validation, scoped queries and atomic intent/terminal/state grouping remain NOT RUN. No executor, dependency, lock, settings or workflow changes. No new exception or live authorization.

## Integrated verification

PR #48 corrected head 08d0a21a16f1bf431af6107692a78de9d5beebcc [candidate CI 49623272116](https://github.com/ShadyLogic/TakleBox/actions/runs/49623272116) PASS both jobs. Merged 2026-12-15 19:09:28 UTC; dev b74bdea6070ac31e60b44033e0d5d640f2d4907a [push CI 49623718870](https://github.com/ShadyLogic/TakleBox/actions/runs/49623718870) PASS both jobs, zero differences. Original candidate CI 49622716529 failed Ruff I001 only; tests 190 passed, 414 subtests passed; import ordering corrected before merge. Main unchanged, dev preserved.
