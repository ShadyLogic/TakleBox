# M3.2c selected capture and sanitization

Date: 2026-12-15. Status: merged and verified via PR #33; R07 partial.

Baseline 57e9285442479625c583214f62c53c6a80be9158, [CI 49586915802](https://github.com/ShadyLogic/TakleBox/actions/runs/49586915802) PASS. [M3.2b receipt](m3-reference-approval.md) records exact candidate and integration.

## Contract

core/capture.py defines CapturePlan (one explicitly reviewed top-level structured response string field mapped to one exact SecretScope; same server, agent and destination only, different exact target tool permitted), sanitize_result (closed flat primitive selection, required fields and types checked, canonical structured cap 65536 bytes and 64 selected fields), and stage_capture. The trusted caller supplies exact executed action, expected operation context and independently verified APPLICATION SUCCESS outcome; raw success alone is insufficient. These typed records are not independent proof of authorization or domain truth. Reject mismatched action/source/target scope, context, errors, missing or malformed secret or unsupported projection. Secret field cannot be selected for output. Raw content and unselected structured fields never forwarded. One capture per call, no implicit overwrite or rotation.

Projection scans selected canonical JSON, keys and decoded string values for caller-provided known SecretValue echoes plus newly extracted value: raw, JSON escaped (ASCII and Unicode), percent/plus encoding, standard and URL-safe base64 (padded/unpadded), hex (lower/upper). Reject whole selected result rather than substitute potentially misleading text. Maximum 64 known values including captured value. Typed validation and sanitization precede store write. Backend exceptions produce fixed errors without backend exception chaining. PendingCapture carries only opaque reference and sanitized selected object, not a raw value. Store write may succeed before failure; never retry dispatch or treat unconfirmed storage as rollback. Pending reference must not become usable until verified state commit; M3.4 must enforce committed-reference gating as well as current-store checks from M3.2b. This standalone staging helper is not connected to the executor; no model publication, durable state, dispatch, or capture authorization bypass introduced.

Limitations: arbitrary unknown strings, transformed/split/novel encodings and dishonest service/classifier can evade known-value scanning; secret minimization and explicit projection remain primary. No universal redaction guarantee. No preparse raw payload size cap, secure erasure, production vault, live credentials, or actual crash guarantee. Full provider message, logging, transport and database canary assertions and durable intent/state commit remain M3.3-M3.6.

| Gate | Expected evidence | Status |
| --- | --- | --- |
| Capture binding | Exact source/target scope, verified application success and context, no overwrite | PASS |
| Selected projection | Reject overlapping, absent or malformed fields; discard raw content and unselected fields | PASS |
| Known-value echoes | Reject raw and supported encoded canaries and earlier known values before write | PASS |
| Failure boundary | Fixed storage diagnostic without raw value or chained backend exception; no retry | PASS |
| Regression | Existing tests and both locked CI jobs | PASS |

GitHub-hosted Ubuntu, Python 3.12, uv 0.10.0, committed lock. Synthetic generated canaries only, no network or I/O in new unit tests. Static review and line length check at authoring; local locked execution NOT RUN. No new dependencies, workflow or repository settings.

## Final M3.2c receipt

PR #33 head 1a92dfe1031913d803afc47311f0b9e6747bdc1c [CI 49587628972](https://github.com/ShadyLogic/TakleBox/actions/runs/49587628972) PASS; integrated dev 8cb64a54097d769d97fcc9064ad225e2115e3d7f [CI 49587889793](https://github.com/ShadyLogic/TakleBox/actions/runs/49587889793) PASS. Both jobs, zero file differences; 129 tests/302 subtests, strict mypy 38 files, Ruff and both audits PASS. Synthetic scope only.
