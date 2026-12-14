# M1.8 final verification gates

Status: implementation verification complete; M1 accepted and promoted. See [final acceptance receipt](m1-acceptance.md). No live inference or real service execution is authorized by this milestone.

## Gate register

| Gate | Status | Evidence or remaining action |
| --- | --- | --- |
| M1.1-M1.7 integrated components | PASS | Individual verification receipts; exact CLI integration c3a248dd, run 49400640713 |
| M1.8a transport edge cases | PASS | Exact integrated dev bf0c55b0, run 49401341980; actual loopback regression tests passed |
| Runtime dependency lock | PASS | M1.5b checksum-verified 36-entry lock, hash-checked install and audits; subsequent CI green |
| M1.8b development dependencies | PASS | Reviewed 73-entry lock; patched pytest 9.0.3; exact integrated dev ba0744c6 passed run 49402936524 |
| Repository protection and required checks | BLOCKED | Maintainer clarified private GitHub Free, no rulesets; procedural-control exception E-M1-01 approved; enforcement remains blocked |
| Promotion CI configuration | PASS | Exact integrated dev b5805b52 passed run 49403498920; main-target execution PASS at PR #18 |
| Final M1 acceptance | PASS | [Final acceptance and promotion receipt](m1-acceptance.md); exact dev/main CI and maintainer approval verified |

## M1.8a scope

Extend existing real loopback HTTP synthetic fixtures. Use distinct ephemeral port endpoints and assert both call logs, not just different namespaces on one endpoint. A 307 redirect to an alternate path or another loopback origin must fail without reaching either unintended destination. Use synchronization events to hold a real in-flight tools/call, observe receipt, then assert timeout classification or task cancellation, cleared snapshot, no subsequent stale dispatch and exactly one wire call. Release held requests in cleanup. No runtime code, dependencies or CI security changes in this candidate. Local execution, lint and type checks NOT RUN; exact candidate CI required.

## Decisions and limitations

Split regression tests from development lock migration to isolate failures; do not treat the acceptance register as passed until all gates are evidenced or explicitly excepted by the maintainer. Timeout/cancellation tests establish client behavior only, not remote rollback or proof of no effect. Redirect tests establish the tested endpoint boundary, not production SSRF protection. No complete inbound JSON byte limit, persistent session semantics, modern protocol negotiation, actual domain effect verification, production policy, secrets or recovery guarantees. No live model, GPU or service validation required for the stated synthetic M1 exit.

## M1.8a integration receipt (2026-12-14)

Exact PR #14 head ad33833fab71993a17da0fba68737ec3701fc634 passed [run 49400916585](https://github.com/ShadyLogic/TakleBox/actions/runs/49400916585) on the first attempt: 55 tests, 78 subtests, static checks, SDK regression, both vulnerability audits and wheel installation. Integrated dev bf0c55b06f73b5090d7a50cdecf611c77023a677 passed [run 49401341980](https://github.com/ShadyLogic/TakleBox/actions/runs/49401341980); comparison reports no file differences. Endpoint, cancellation, timeout and redirect regression gates are complete within synthetic scope.

## M1.8b development-lock candidate

Exact pins match previously successful tools: Ruff 0.15.0, mypy 1.19.1, pytest 9.0.2, types-PyYAML 6.0.12.20261103, pip-audit 2.10.1 and uv_build 0.10.0. Pin jsonschema 4.26.0 and uvicorn 0.57.0 for the historical SDK probe. Runtime direct requirements unchanged. Both existing CI job names, checkout/setup-python action revisions, least-privilege permissions and loopback-only network namespace remain unchanged. The SDK probe uses the same locked dependency graph, not a newly resolved independent compatibility environment. Historical experiments/m0/requirements.in remains as evidence, not an active CI input.

Initial CI must fail closed on the stale lock. Package job emits the actual TOML-validated expanded lock and SHA-256; review and commit before rerunning. SDK job fails stale lock without installing. Once locked, sync dependencies first without installing the project, then install project without separate build isolation using the locked backend. Run tools directly from .venv, audit separate runtime and combined development hash exports, build without independent backend resolution, and verify runtime-only wheel installation including offline CLI demo. Do not suppress audit findings. Bootstrap uv itself is exact version 0.10.0 installed with no dependencies, but its wheel hash and the hosted runner/Python distribution are not pinned by the project lock; no bit-for-bit environment claim. Local execution NOT RUN. Repository protection remains independently BLOCKED until maintainer inspection; no settings changes.

## M1.8b integration receipt (2026-12-14)

PR #15 initial run 49401718550 intentionally failed stale-lock validation. Generated 73-entry lock (72 external packages, 906 artifact hashes) was reviewed and checksum-verified; all 36 prior package versions preserved. Run 49401981249 on a6791b66 passed 55 tests/78 subtests and runtime audit but development audit reported PYSEC-2026-1845 for pytest 9.0.2. Updated to audit-reported fix 9.0.3, regenerated lock in run 49402463436 and independently verified SHA-256 46bb7aedc1dc06ef0e69fbb633e18b57c8f42555b32dc0101352844bc94a79a5. Only pytest and project pin metadata changed. Final PR head 849e55cebf7d65986337d4124d1a2e221d59bd57 passed [run 49402690141](https://github.com/ShadyLogic/TakleBox/actions/runs/49402690141), both jobs, 55 tests/78 subtests, lint, strict typing, license metadata inventory, runtime/development audits with no known vulnerabilities and clean wheel build/install including CLI demo. No suppression or exception. Integrated dev ba0744c6565fa34d4797abb3f8fc64b3d7cd44c3 passed [run 49402936524](https://github.com/ShadyLogic/TakleBox/actions/runs/49402936524), no file differences. License inventory is not a full legal audit; hosted runner and uv bootstrap limitations remain as above.

## M1.8c repository protection preparation

Candidate extends pull_request target branches from dev to dev and main, preserving workflow name, job names (sdk-spike and package-checks), checks, lock, permissions and isolation. This permits promotion PRs to receive the same checks before merge rather than only after main push. Exact PR and integrated dev verification required; actual main-target PR trigger NOT RUN until promotion. Maintainer should inspect existing rulesets, confirm active enforcement for dev/main, no bypass, required PR and conversation resolution, no force pushes/deletion, automatic head deletion off, no linear-history requirement for merge-commit promotion, and add the two actual GitHub Actions check contexts after successful baseline. Zero required formal approvals remains the prior maintainer decision; human review remains procedural. Recommend requiring current base before merge, without merge queue. Verify non-destructively on ordinary PRs and rule insights where available. Settings access through connector BLOCKED, no settings changed. If private-repository plan prevents enforcement, record explicit maintainer exception or resolve before M1 acceptance.

## M1.8c integration receipt and governance clarification (2026-12-14)

PR #16 head 206f99c27bd0467e51fcf8467cb085df52238f45 passed [run 49403221938](https://github.com/ShadyLogic/TakleBox/actions/runs/49403221938). Exact integrated dev b5805b52a7ec0b5ec1884c0953199e2d894454e4 passed [run 49403498920](https://github.com/ShadyLogic/TakleBox/actions/runs/49403498920); no file differences. Both jobs passed, 55 tests and 78 subtests, lint, strict types, audits, wheel and offline demo. Maintainer clarified GitHub Free/private repository, no rulesets. This supersedes the earlier assumptions about configured rules; the previous checklist is historical and cannot be enforced under the current plan. No settings were changed. Proposed exception and compensating controls are in m1-acceptance.md; enforcement remains BLOCKED, actual main-target CI NOT RUN, acceptance awaits maintainer decision.

## Final closure

Historical pending gates above resolved by PRs #17 and #18; see [final acceptance receipt](m1-acceptance.md). Platform enforcement remains BLOCKED with E-M1-01 approved. Actual main-target CI and exact main push PASS; dev preserved.
