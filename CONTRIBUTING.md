# Contributing

## Review and merging
Start from latest main and create a focused docs/*, feat/* or fix/* branch. Open a PR against main. A dev-to-main promotion workflow may be adopted later by an explicit decision; do not assume branch protections exist. The maintainer performs final review and authorizes merges, releases and deployment. Do not force-push shared branches or bypass checks.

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
CI must use synthetic models and MCP servers, temporary databases and restricted networking. Live integration testing requires explicit operator approval and disposable test identities/resources. Keep secrets outside logs and artifacts; redact evidence before sharing. Do not modify live ScopeWeaver, other repositories, host infrastructure or unrelated services during tests. Documentation-only checks may be lightweight; substantive contract changes must trigger affected suites once implemented.

## Acceptance
Record PASS, FAIL, SKIPPED, BLOCKED or NOT RUN per gate. Do not promote a milestone based on anecdotal success or a historical run. Maintainer approval and exact-candidate evidence are required. Track deferred work and exceptions with rationale, risk, owner and follow-up.
