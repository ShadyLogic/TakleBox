# M3.2a synthetic scoped secret store

Date: 2026-12-15. Status: candidate; R07 partial, candidate CI NOT RUN.

Baseline 7e339b032cd6d888e018a2da93d06752af4730f6, [CI 49583651197](https://github.com/ShadyLogic/TakleBox/actions/runs/49583651197) PASS. [M3.1 receipt](m3-references.md) records exact candidate/integration evidence.

## Contract

core/secret_store.py defines SecretValue (nonempty UTF-8 string, at most 16384 bytes; repr excludes value) and synchronous SecretStore protocol. src/taklebox/secret_store.py implements InMemorySecretStore, a separate serial synthetic adapter, no dependency, I/O or persistent storage. One active value per exact SecretScope; put cannot overwrite. Generated IDs combine random store namespace and monotonic issuance counter, independent of values. A rotate requires exact current reference and increments generation; revoke requires exact current reference; recapture allocates new ID. Scope comparison independently supplied by trusted caller includes agent, server, exact tool/schema, destination and managed field. Missing, stale, mismatched or forged reference fails with fixed diagnostic. Current reference lookup is trusted metadata, not authorization. Capacity 256 active entries and bounded lifetime counter. No automatic rotation, fallback, cross-scope transfer, or lookup by raw value.

Python objects remain accessible to trusted in-process code, including direct attribute access and generic serialization; repr suppression is not a secret isolation mechanism. Do not serialize SecretValue or pass it to model, policy, approval, ledger or logs. No secure erasure, at-rest encryption, production vault, thread safety or restart persistence claimed. Synthetic canary tests cover default repr/str and fixed exceptions only. M3.2b binds approvals to references, M3.2c captures and sanitizes selected data, M3.4 performs trusted post-approval resolution and full schema validation in the existing executor. No runtime execution path changed.

## Verification gates

| Gate | Expected evidence | Status |
| --- | --- | --- |
| Scoped lifecycle | Exact put/current/resolve, no overwrite, rotation/revocation and fresh recapture ID | NOT RUN |
| Isolation | Deny cross-agent/server/tool/schema/destination/field, forged and stale refs; no state mutation on failure | NOT RUN |
| Restart and capacity | Empty replacement store rejects old refs; bounded active entries and current revocation releases capacity | NOT RUN |
| Synthetic value boundaries | UTF-8 byte cap, invalid encoding, repr and fixed diagnostic canary assertions | NOT RUN |
| Regression | Both unchanged locked CI jobs and existing M2/M3.1 tests | NOT RUN |

GitHub-hosted Ubuntu, Python 3.12, uv 0.10.0, committed lock. No real credentials or network in new tests; canaries generated in memory. Static review only at authoring. No local runtime test claimed. No new dependencies, settings, CI changes or deployment.
