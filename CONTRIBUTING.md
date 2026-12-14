# Contributing

## Review and merging
Start from latest dev and create a focused docs/*, feat/*, fix/* or test/* branch. Open a PR against dev; normally squash merge after maintainer review. Promote accepted dev to main only via a maintainer-reviewed merge-commit PR. Verify the exact dev candidate and post-promotion main commit once CI exists. No routine direct pushes to dev or main.

The maintainer confirmed repository settings on 2026-12-14: main default; merge and squash enabled, rebase and auto-merge disabled; automatic head-branch deletion initially enabled, subsequently confirmed disabled after the M0 promotion incident; integration branch rules requiring PRs and conversation resolution, blocking force pushes/deletion, zero mandatory GitHub approvals (human review still required), no bypass and no required status checks yet. Preserve dev as a long-lived branch and verify deletion protection before promotion. Actions enabled with read-only default workflow permissions and no workflow PR creation/approval. These settings are operator-reported, not independently inspected or enforcement-tested. Required check contexts must be configured only after successful baseline CI and verified enforcement; until then, treat missing checks as NOT RUN, not PASS. The maintainer performs final review and authorizes merges, releases and deployment. Do not force-push shared branches or bypass checks.

## M0 promotion incident
The dev ref disappeared after PR #5 was merged. It was restored at its exact pre-promotion SHA 638f5f2cbda31d2068b21844bfb64b708416466b. Automatic deletion was suspected but not independently established as the cause. The maintainer confirmed disabling automatic head-branch deletion. Verify dev remains present after future promotion. Never use destructive tests to check enforcement; review settings and observed checks safely. See docs/verification/m0-acceptance.md.

## Before a PR
Read AGENTS.md, architecture, threat model and current milestone. Record design changes in a dated decision record; keep interfaces versioned. Limit patches to the approved scope. Review the entire diff, including dependencies, deleted files and docs links. Prefer locked reproducible dependencies, inexpensive isolated tests and one consolidated CI run per candidate. Inspect failed job logs before retrying. Never disable required checks, suppress security findings or silently skip tests.

## PR evidence template
- Objective and milestone/requirement IDs
- Scope and non-goals
- Architecture/contract changes and compatibility
- Security/privacy impact and secret handling
- Verification: exact SHA, environment, fixture version, commands, results and CI links
- Remaining limitations, rollback/recovery and next actions

## Testing
The M1.8b candidate uses the committed runtime/development uv.lock in both CI jobs. Use Python 3.12 and uv 0.10.0, sync locked dependencies with --no-install-project, then sync --locked --no-build-isolation to use the reviewed backend. Do not use ad hoc uvx or uv run --with overlays for acceptance checks. Lock changes must be reviewed before tests count as passing. The old M0 requirements file is historical evidence; the SDK probe now runs against the reviewed project graph.

CI must use synthetic models and MCP servers, temporary databases and restricted networking. Live integration testing requires explicit operator approval and disposable test identities/resources. Keep secrets outside logs and artifacts; redact evidence before sharing. Do not modify live ScopeWeaver, other repositories, host infrastructure or unrelated services during tests. Documentation-only checks may be lightweight; substantive contract changes must trigger affected suites once implemented.

## Acceptance
Record PASS, FAIL, SKIPPED, BLOCKED or NOT RUN per gate. Do not promote a milestone based on anecdotal success or a historical run. Maintainer approval and exact-candidate evidence are required. Track deferred work and exceptions with rationale, risk, owner and follow-up.
