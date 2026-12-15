# M2.1 shared argument validation

Status: merged and verified via PR #20; exact PR and integrated CI PASS. R03 partial implementation, not complete M2 acceptance.

Baseline: ADR 0003 reviewed and merged via PR #19, candidate 5e0c210d156b0d6829ba4dbe0b3357d30e1d4015, [PR run 49405545173](https://github.com/ShadyLogic/TakleBox/actions/runs/49405545173) PASS. Integrated dev 3459ac895ee5885dc3b34be39af1836da18d32db, [push run 49405726980](https://github.com/ShadyLogic/TakleBox/actions/runs/49405726980) PASS; zero file differences, both jobs verified.

## Contract

core/validation.py provides project_flat_schema and validate_arguments using one supported schema parser. The registry translates sanitized SchemaError to RegistryError; fixture execution independently validates projected and authoritative effective schemas before dispatch. No coercion or schema reference resolution. Root must be object with properties; required is a unique list of defined names, default empty. Supported property types: string, boolean, integer (Python int excluding bool), number (finite int/float excluding bool). Unknown keywords and nested/array/union constraints are rejected rather than silently discarded. Only string title/description metadata is accepted. Object properties are closed locally, including when additionalProperties is absent in the provider-facing shape; explicit false is accepted, other values rejected. This is intentionally not a general JSON Schema implementation. Preserve existing projection format and original effective schema digest.

Schema and argument caps are each 65536 bytes of canonical ASCII JSON, inclusive, checked before decoding the canonical snapshot in this validator. JsonObject itself already parses/canonicalizes, rejects duplicate keys and nonfinite numbers; this is not an inbound preparse network limit. UTF-8 user content is preserved by JSON decoding, but escaped Unicode consumes canonical bytes. A new cap may reject previously accepted large fixture schemas/arguments. No new dependency or lock change; no live execution, hooks, policy or approval introduced.

## Verification gates

| Gate | Expected evidence | Status |
| --- | --- | --- |
| Shared validation | Positive primitive/optional/empty schemas; bool versus numeric, missing and extra fields, malformed and unsupported schemas | PASS |
| Independent final check | Projected acceptance does not imply effective acceptance; synthetic projection drift yields INVALID and zero dispatch | PASS |
| Size limits | Exact and over-limit canonical bytes, escaped Unicode, oversized proposal no dispatch | PASS |
| Regression | Existing registry, fixture engine, provider, transport, offline demo and full locked CI | PASS |

Run both existing CI jobs, on GitHub-hosted Ubuntu with Python 3.12 and uv 0.10.0, using committed lock. Final receipt: PR #20 head 7c2c6f8a2acb61169f77a1c53e678d5a05f2dae2 [CI 49406260637](https://github.com/ShadyLogic/TakleBox/actions/runs/49406260637) PASS; integrated dev 0f927a08a482ddb2174b36c76b8c9de1e0b1bd9e [CI 49406422171](https://github.com/ShadyLogic/TakleBox/actions/runs/49406422171) PASS. Both jobs completed successfully; zero file differences. No live provider/service; no durable approval, policy, credential, ledger or production security claims. Trusted preparation and final post-transformation validation remain M2.5, broader schema dialect support is deferred. Next M2.2 immutable action and trusted grant/effect policy.
