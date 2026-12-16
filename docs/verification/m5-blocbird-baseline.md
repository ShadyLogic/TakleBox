# M5.1 BLOCBIRD baseline validation runbook

Status: TECHNICAL BASELINE PASS per operator-supplied report dated 2026-12-15; maintainer acceptance verified via PR #65. M5.2 live execution BLOCKED. Execute only after integrated M5.0 design and closure CI PASS. Use Codex on BLOCBIRD as an operator-supervised one-time mission; GitHub remains source of truth. No need for repeated manually pasted tests. Baseline is accepted M4 main ea6ce4b60ed0e2e56ae655d54d65edb1d00f1215, tree 4b6a7256f5c356e32b549144b9638503a68410cd, [CI 49659324775](https://github.com/ShadyLogic/TakleBox/actions/runs/49659324775). Verify ref and tree before building; stop on mismatch.

## Mission and boundaries

1. Read AGENTS.md, CONTRIBUTING.md, ADR 0006 and this runbook at the verified integrated design ref. Report OS/architecture, CPU, installed RAM, available disk, GPU/VRAM/driver, Python, uv, Ollama version, loopback listener and installed model tags/digests where available. Use read-only checks, no model pull, no inference or remote MCP call. Do not assume the previous inventory remains accurate. Do not include host identifiers, private paths, credentials, raw logs or network details in public repo evidence.
2. Use an explicitly selected fresh user-owned validation directory and clean checkout of the exact accepted main commit. Do not modify existing repositories, ScopeWeaver services, Ollama service configuration, host firewall, drivers or databases. Verify git status, exact SHA/tree and Python 3.12/uv 0.10.0 availability. If prerequisite missing or disk/permissions inadequate, report BLOCKED and request authorization for any host/package changes. Dependency download using the locked graph is part of the isolated build; do not regenerate lock or install system-wide.
3. In checkout use committed CI commands: uv lock --check, uv sync --locked --no-install-project, uv sync --locked --no-build-isolation, uv pip check --python .venv/bin/python. Run pinned .venv/bin/ruff check src tests, .venv/bin/ruff format --check src tests, .venv/bin/mypy src tests. Run .venv/bin/python -m pytest -q using the same unprivileged loopback-only isolation strategy as CI; if not available do not weaken isolation or silently skip tests. Build/install clean wheel using the committed CI procedure, outside existing env where appropriate. Record exact exit codes, counts and deviations. No lock changes or speculative fixes on host; report bugs for a GitHub PR.
4. Run installed CLI --version, validate examples/agent.yaml and demo from the isolated checkout. Record selected JSON and exit codes only. Verify offline demo stays synthetic; discovery or real model is not required for this baseline. Report any missing Ollama capability or local tooling separately, do not claim M5.2 complete.
5. Return a sanitized acceptance receipt with verified SHA/tree, environment/tool versions, commands, PASS/FAIL/BLOCKED/NOT RUN, test counts, host resource inventory and recommended next action. Keep private hardware detail and absolute local paths in operator-only receipt; public repo gets reviewed sanitized summary. No direct commits to integration branches, no service restart, external writes or deployment. Leave validation checkout isolated and available for later review.

M5.1 PASS requires the exact locked build, checks and synthetic CLI validation on BLOCBIRD, plus recorded local Ollama readiness (or explicit blocker before M5.2). Local live model tool execution is a separate M5.2 gate. Do not interpret successful demo as evidence of real inference.

## Sanitized technical baseline receipt

Source: maintainer-supplied Codex M5.1 acceptance report, observed 2026-12-15 UTC. Detailed hardware/model inventory, host paths and raw evidence retained locally; do not publish the operator receipt verbatim. Accepted main SHA ea6ce4b60ed0e2e56ae655d54d65edb1d00f1215 and tree 4b6a7256f5c356e32b549144b9638503a68410cd verified before locked build; design dev 3663fe4e819a544d42464b468bdc9672113bd44c tree 38db54eb04fb90a6940050430f5032d121ddfce6. [Design integrated CI 49660915670](https://github.com/ShadyLogic/TakleBox/actions/runs/49660915670) and [baseline main CI 49659324775](https://github.com/ShadyLogic/TakleBox/actions/runs/49659324775) PASS both required jobs. Local results below reported by Codex, not independently rerun by contributor.

| Gate | Disposition and evidence |
| --- | --- |
| Checkout/lock/storage | PASS: clean exact detached baseline; lock SHA-256 unchanged; all generated files and caches on verified mounted storage, not system SSD |
| Locked build | PASS: managed Python 3.12.12, uv/uv_build 0.10.0; lock check, both locked syncs and pip check exit 0 |
| Ruff/mypy | PASS: 62 files formatted, mypy 62 files, lint exit 0 |
| Tests and SDK probe | PASS: 278 tests, 448 subtests in 76.04s; compatibility probe exit 0 |
| Network isolation | PASS within baseline: noninteractive sudo and rootless unshare loopback setup unavailable; rootless bwrap verified distinct network namespace, loopback only with working bind, nonroot UID, zero capabilities, NoNewPrivs and mounted temporary storage. No isolation waiver. |
| Audits and wheel | PASS: both hash-locked dependency audits reported no known vulnerabilities; clean wheel build/install/import and pip check PASS |
| CLI | PASS: version 0.1.0.dev0, validate and demo exit 0; one synthetic read with protocol evidence, no state delta or live execution |
| Host readiness | PASS: read-only inventory recorded; physical DIMM metadata BLOCKED by permissions; limited sampled GPU headroom requires recheck before loading model |
| Ollama readiness | BLOCKED for live use: shared daemon 0.40.21 reports cloud enabled; installed model metadata observed, not actual tool-call capability or full effective context proof |
| Actual local inference and M5.2 | NOT RUN / BLOCKED: exact pre-generation accounting unsupported, isolated local-only endpoint not established |

No model pulls, remote MCP, tracked edits, integration pushes, service restarts or host configuration changes reported. No new exception. Recommend M5.1 acceptance on maintainer merge of this receipt and fresh exact candidate/integrated CI; M5.2 does not inherit a PASS. Next [accounting feasibility](m5-accounting-feasibility.md).

## Integrated acceptance receipt

PR #65 head 112d119567a4995e218dac994386569c73a30ae6 [candidate CI 49676863770](https://github.com/ShadyLogic/TakleBox/actions/runs/49676863770) PASS both jobs. Maintainer merged 2026-12-16 04:01:14 UTC; dev a73d5e40e19da9b545ee4d38a28e88a1ea0bb740 [integrated CI 49714771143](https://github.com/ShadyLogic/TakleBox/actions/runs/49714771143) PASS both jobs. Zero candidate/integrated file differences, main unchanged, dev preserved. M5.1 ACCEPTED; no inference acceptance implied.
