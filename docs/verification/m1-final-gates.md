# M1.8 final verification gates

Status: in progress; acceptance NOT RUN. No live inference or real service execution is authorized by this milestone.

## Gate register

| Gate | Status | Evidence or remaining action |
| --- | --- | --- |
| M1.1-M1.7 integrated components | PASS | Individual verification receipts; exact CLI integration c3a248dd, run 49400640713 |
| M1.8a transport edge cases | PASS | Exact integrated dev bf0c55b0, run 49401341980; actual loopback regression tests passed |
| Runtime dependency lock | PASS | M1.5b checksum-verified 36-entry lock, hash-checked install and audits; subsequent CI green |
| M1.8b development dependencies | NOT RUN | PR candidate adds exact development pins and uses one lock for both CI jobs; generated lock must be reviewed and committed before verification |
| Repository protection and required checks | BLOCKED | Connector exposes no ruleset or branch-protection read endpoint; maintainer must inspect settings and authorize any changes. Do not test protections destructively |
| Final M1 acceptance | NOT RUN | Exact final candidate and integrated dev evidence plus maintainer approval; promote via reviewed merge-commit PR only |

## M1.8a scope

Extend existing real loopback HTTP synthetic fixtures. Use distinct ephemeral port endpoints and assert both call logs, not just different namespaces on one endpoint. A 307 redirect to an alternate path or another loopback origin must fail without reaching either unintended destination. Use synchronization events to hold a real in-flight tools/call, observe receipt, then assert timeout classification or task cancellation, cleared snapshot, no subsequent stale dispatch and exactly one wire call. Release held requests in cleanup. No runtime code, dependencies or CI security changes in this candidate. Local execution, lint and type checks NOT RUN; exact candidate CI required.

## Decisions and limitations

Split regression tests from development lock migration to isolate failures; do not treat the acceptance register as passed until all gates are evidenced or explicitly excepted by the maintainer. Timeout/cancellation tests establish client behavior only, not remote rollback or proof of no effect. Redirect tests establish the tested endpoint boundary, not production SSRF protection. No complete inbound JSON byte limit, persistent session semantics, modern protocol negotiation, actual domain effect verification, production policy, secrets or recovery guarantees. No live model, GPU or service validation required for the stated synthetic M1 exit.

## M1.8a integration receipt (2026-12-14)

Exact PR #14 head ad33833fab71993a17da0fba68737ec3701fc634 passed [run 49400916585](https://github.com/ShadyLogic/TakleBox/actions/runs/49400916585) on the first attempt: 55 tests, 78 subtests, static checks, SDK regression, both vulnerability audits and wheel installation. Integrated dev bf0c55b06f73b5090d7a50cdecf611c77023a677 passed [run 49401341980](https://github.com/ShadyLogic/TakleBox/actions/runs/49401341980); comparison reports no file differences. Endpoint, cancellation, timeout and redirect regression gates are complete within synthetic scope.

## M1.8b development-lock candidate

Exact pins match previously successful tools: Ruff 0.15.0, mypy 1.19.1, pytest 9.0.2, types-PyYAML 6.0.12.20261103, pip-audit 2.10.1 and uv_build 0.10.0. Pin jsonschema 4.26.0 and uvicorn 0.57.0 for the historical SDK probe. Runtime direct requirements unchanged. Both existing CI job names, checkout/setup-python action revisions, least-privilege permissions and loopback-only network namespace remain unchanged. The SDK probe uses the same locked dependency graph, not a newly resolved independent compatibility environment. Historical experiments/m0/requirements.in remains as evidence, not an active CI input.

Initial CI must fail closed on the stale lock. Package job emits the actual TOML-validated expanded lock and SHA-256; review and commit before rerunning. SDK job fails stale lock without installing. Once locked, sync dependencies first without installing the project, then install project without separate build isolation using the locked backend. Run tools directly from .venv, audit separate runtime and combined development hash exports, build without independent backend resolution, and verify runtime-only wheel installation including offline CLI demo. Do not suppress audit findings. Bootstrap uv itself is exact version 0.10.0 installed with no dependencies, but its wheel hash and the hosted runner/Python distribution are not pinned by the project lock; no bit-for-bit environment claim. Local execution NOT RUN. Repository protection remains independently BLOCKED until maintainer inspection; no settings changes.
