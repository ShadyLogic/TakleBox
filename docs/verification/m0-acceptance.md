# M0 acceptance report

Date: 2026-12-14. Disposition: **accepted and promoted with explicitly scoped M1 follow-ups**. Maintainer merged acceptance PR #4 and promotion PR #5; exact dev/main push checks passed. No production runtime claim.

## Evidence

- PR #1: foundation documentation merged to main; dev created from a5f06501271b13f0f3ef7089d7621141ea982207.
- PR #2: runtime landscape and dev workflow merged to dev at 8769f2dbc9ee775fd89c43a13008bf7442f12ff8. Repository settings confirmed by maintainer, not independently enforcement-tested.
- PR #3: explicit no-project-license decision, mock compatibility experiment and baseline CI. Tested head 743c544c9e3003f1cd789ea481cf5910eb36a6ec; [successful run 49380779663](https://github.com/ShadyLogic/TakleBox/actions/runs/49380779663), job 151978540702. Merged dev 30b6c3e7e88953cc7de10ce119ee19c22ba41891. Verified identical blob IDs for tested and merged script (11deb58d15cbbcdc57240370a5944a16f7495fd8), requirements (613a0e423feedc7e4e6d080872918be6cf8e6b25) and original workflow (289d802b1cb1d7e19dcfc433b8663136f959aaee). Original workflow did not run on dev push; no exact integrated-run claim.
- Environment: GitHub-hosted Ubuntu, Python 3.12.16, MCP 2.3.0, Ollama 0.6.5, JSON Schema 4.26.0, Uvicorn 0.57.0, HTTPX 0.29.0. 32 installed dependencies, hash resolution recorded in workflow log. SDK experiment used real loopback-only mock MCP endpoints and simulated Ollama HTTP, not live inference or real services.
- Commands are in the tested workflow: uv pip compile --generate-hashes, uv pip sync --require-hashes, uv pip check, isolated compatibility.py execution, uvx pip-audit with hash-pinned resolved requirements. Audit reported no known vulnerabilities at time of run. License metadata reviewed for all 32 entries: MIT/MIT-0, BSD-3-Clause, Apache-2.0, PSF-2.0, MPL-2.0 (certifi), and cryptography's Apache-2.0 OR BSD-3-Clause. Preserve applicable third-party terms; not a full legal or redistribution audit.

## Acceptance matrix

| Gate | Status | Basis |
| --- | --- | --- |
| Architecture and scope | PASS | System design, independent provider/transport boundaries, non-goals |
| Requirements/contracts | PASS | R01-R20, interface sketches, execution/state/config specs |
| Threat model and verification plan | PASS | T01-T12 and milestone/negative/recovery test plan; design only |
| Alternatives and technology selection | PASS within mock scope | Landscape, ADR 0002, pinned probe |
| Project licensing decision | PASS | Maintainer explicitly chose no project license; third-party obligations remain |
| Branch workflow definition | PASS | Dev/main policy documented and settings maintainer-confirmed |
| SDK probe S01-S08 | PASS within scope | Exact PR #3 run, application rejection, timeout, local policy and narrow synthetic secret canary |
| S09 dependency audit/inventory | PASS within scope | Hash resolution, dependency consistency, metadata review, no known vulnerabilities reported |
| S10 discovery | PASS single-page; multi-page NOT RUN | Cursor loop present; multi-page actual wire fixture not exercised |
| Maintainer acceptance and exact post-integration CI | PASS | PR #4, dev run 49385599277, PR #5, main run 49385865906 |
| Production implementation/live integration | NOT RUN | Out of M0 scope |

## Proposed deferrals and residual risk

| Item | Disposition | Owner / due |
| --- | --- | --- |
| Multi-page MCP wire, cursor cycles/limits and protocol compatibility | Complete contract coverage before M1 exit; no claim of broad server compatibility yet | Runtime contributor, M1 |
| Committed reviewed lockfile; pin CI bootstrap and modern actions | Retain resolved candidate evidence, review lock/advisories and replace Node 20 action pins; do not weaken audit | Runtime contributor, M1 |
| Ruleset enforcement and required status checks | Maintainer confirmed settings, but enforcement NOT RUN. Verify protection and select stable check contexts after M1 baseline; no bypass or direct integration pushes | Maintainer and contributor, M1 |
| Live Ollama behavior, credential isolation beyond toy fixture, recovery, production isolation | No live or production guarantee; defer to applicable roadmap gates; do not expose actual credentials | M1+ as specified |

## Promotion gates

The acceptance PR adds push validation for dev and main using the existing probe (workflow trigger change only; probe and requirements unchanged). Review this PR, inspect its actual CI, and merge only if approving the scoped deferrals. Verify successful run on exact merged dev head. Open a maintainer-reviewed dev-to-main promotion PR, use a merge commit to preserve integration history, and verify exact main push checks. Do not delete dev. Capture run/commit references in a follow-up acceptance receipt when available. Do not claim M0 closed or start M1 before these gates succeed or an explicit approved exception. A docs-only acceptance record does not certify code not yet written.

If checks fail, retain evidence, diagnose and fix on a focused branch. Rollback by reviewed revert PR, not force-push or changing repository protections. No deployment, live tool calls, licensing grants or new production dependencies are authorized by this acceptance.

## Final promotion receipt (2026-12-14)

- PR #4 tested candidate 4f0b0f869d69a009832be9b1d1869e902776ab25 passed run 49385248960. Maintainer merge approved scoped deferrals; integrated dev 638f5f2cbda31d2068b21844bfb64b708416466b passed [run 49385599277](https://github.com/ShadyLogic/TakleBox/actions/runs/49385599277), job 151995705092.
- PR #5 merged with a merge commit; exact promoted main f5eb7a3ab4b5d33c13f1d2fe05c52c1d239e9602 passed [run 49385865906](https://github.com/ShadyLogic/TakleBox/actions/runs/49385865906), job 151996617268. Reviewed logs confirm mock S01-S08, S09 audit (no known vulnerabilities reported), S10 single-page discovery. Multi-page remains NOT RUN. No live model/production security claim.
- dev was unexpectedly absent after promotion (API 422 and branch listing); restored at original 638f5f2cbda31d2068b21844bfb64b708416466b and verified. Automatic deletion suspected, not confirmed as root cause. Maintainer confirmed automatic head-branch deletion disabled after restoration. Ruleset enforcement remains NOT RUN. No integration history lost and main unchanged by restoration.
- M0 closed; M1 follow-ups remain mandatory as documented. Receipt originally recorded on PR #5; this update preserves it in Git.
