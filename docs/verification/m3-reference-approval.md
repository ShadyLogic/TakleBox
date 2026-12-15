# M3.2b reference-bound action and approval

Date: 2026-12-15. Status: merged and verified via PR #32; R05/R07 partial.

Baseline 9dd15dc4ed9b251a52d6e756cbb63138a864c435, [CI 49584886225](https://github.com/ShadyLogic/TakleBox/actions/runs/49584886225) PASS. [M3.2a receipt](m3-secret-store.md) records exact candidate and integration.

## Contract

PolicyGrant declares a trusted bounded tuple of exact managed fields; empty grant data and secret-free EffectiveAction digest retain v1 representation. Reference-bearing actions use digest v2, binding opaque ID, generation, reference version and field in canonical field order, along with existing action identity, exact tool/schema, agent, destination and policy/state versions. Reference metadata only; never resolve or hash raw values. Policy prepares the managed projection from store.current for each independently constructed exact scope; no model-supplied reference or managed field. All managed grants require explicit approval, even independently classified reads; destructive actions still denied. Current reference set checked again at policy evaluation, approval recording and consumption; missing/rotated/revoked/mismatched references fail closed. Existing ApprovalBook single-use, expiry and policy checks remain; stale decision burns on first consume attempt. No parallel dispatch path.

M2 executor excludes managed grants from model exposure, and its policy calls without a store cannot authorize managed actions. M3.4 will compose managed projection, resolution, final schema, intent and dispatch under the existing executor; this change is not credential execution. No concurrency guarantee, production vault, durable approvals, live credentials, or sanitization of arbitrary strings supplied as nonsecret args. Store is a trusted serial boundary; backend exceptions converted to fixed errors. M3.2c adds capture/sanitization.

| Gate | Expected evidence | Status |
| --- | --- | --- |
| Action identity | v1 digest preserved, v2 reference binding order-independent and generation-sensitive | PASS |
| Policy | Exact store scope and references, missing/forged binding and managed model fields denied | PASS |
| Approval | Current reference recheck, rotation/revocation, mismatch and single-use | PASS |
| Regression | Existing M2 and M3 tests and both locked CI jobs | PASS |

GitHub-hosted Ubuntu, Python 3.12, uv 0.10.0, committed lock. Synthetic values only, no network or I/O in new unit tests. Static review and line length check only at authoring; no local locked execution claimed. No dependencies, workflow or settings changes.

## Final M3.2b receipt

Initial CI 49585738570 FAIL (strict mypy list invariance only); corrected explicit list[JsonValue] annotation, no test or behavior changes. PR #32 final head 1b003355c1670453b6590078b6870494d5c2674a [CI 49586736635](https://github.com/ShadyLogic/TakleBox/actions/runs/49586736635) PASS; integrated dev 57e9285442479625c583214f62c53c6a80be9158 [CI 49586915802](https://github.com/ShadyLogic/TakleBox/actions/runs/49586915802) PASS. Both jobs, zero file differences; 123 tests/277 subtests, strict mypy 36 files, Ruff and both audits PASS. Synthetic scope only.
