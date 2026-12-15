# M4.1a typed ledger records

Status: CANDIDATE, CI NOT RUN at authoring. [ADR 0005](../decisions/0005-ledger-context-replay.md) accepted in PR #45, [candidate CI](https://github.com/ShadyLogic/TakleBox/actions/runs/49619331153) and [integrated CI](https://github.com/ShadyLogic/TakleBox/actions/runs/49619508884) both PASS, zero differences. Base dev 469d392b059cd50177b79aa7677f6c5aafe68871.

R08/R09, T02/T05/T06/T10: closed discriminated immutable events, runtime-owned attempt sequence, bounded UTF-8 metadata, exact tool and sanitized action digest, typed reason/outcome, reviewer and earlier source link shape. Explicit canonical fixed-array JSON codec, unknown versions/extra fields/invalid types/oversized or noncanonical records rejected with fixed errors. No generic payload, raw arguments, raw model IDs, free-form diagnostics, raw credential values or monotonic approval deadlines. ActionBinding.from_action requires a trusted already validated action and is not authorization. Trusted scope, configured tool name, versions, reviewer and runtime identities must be nonsecret; shape checks cannot detect arbitrary secrets in these metadata fields. Digest is the existing effective-action digest, not an injected-wire digest.

Tests in tests/test_ledger.py cover roundtrip, structural constraints, local evidence semantics, UTF-8 boundaries, malformed/oversize/noncanonical inputs, fixed errors and a synthetic argument canary absent from encoded records and repr. The 16384 event/run ceiling, 256 query page ceiling and 16 MiB export ceiling are contract constants; actual sequence admission/query/export enforcement is not implemented yet. Structural checks alone cannot establish legal lifecycle, approval or causal provenance: M4.1b validates full bounded ordered streams and links; M4.2 adds atomic storage and executor composition. No change to existing execution or persistence paths. No new dependencies or workflow changes. All M4 acceptance and live checks NOT RUN. Locked CI is authoritative; local locked checks NOT RUN.

Decision: split M4.1 into value/codec and lifecycle increments to keep review focused. No new exception.

## Integrated verification

PR #46 exact head d456a81e3f6035aecbbd466611b837a4e5a3ec4c [candidate CI 49620245546](https://github.com/ShadyLogic/TakleBox/actions/runs/49620245546) PASS both jobs. Merged 2026-12-15 18:53:45 UTC; dev d49f755624a6761ba36f4bf33a6ca20472a52263 [push CI 49620486226](https://github.com/ShadyLogic/TakleBox/actions/runs/49620486226) PASS both jobs, zero file differences. Main unchanged; dev preserved. M4.1b may proceed.
