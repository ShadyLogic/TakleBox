# Contributing

## Review and merging
Start from latest dev and create a focused docs/*, feat/*, fix/* or test/* branch. Open a PR against dev; normally squash merge after maintainer review. Promote accepted dev to main only via a maintainer-reviewed merge-commit PR. Verify the exact dev candidate and post-promotion main commit once CI exists. No routine direct pushes to dev or main.

The maintainer reported on 2026-12-14 that main is default; merge and squash are enabled, rebase and auto-merge disabled; automatic head-branch deletion was disabled after the M0 incident; Actions defaults to read-only workflow permissions without workflow PR creation/approval. The maintainer subsequently clarified that the private repository uses GitHub Free and has no rulesets. This supersedes earlier descriptions of configured integration rules. Platform-enforced PRs, required checks, deletion and force-push protection are unavailable or not established. The procedural controls remain mandatory for contributors: review the exact diff, resolve review conversations, require successful sdk-spike and package-checks on the latest PR candidate, verify integrated push CI, never directly push or force-push integration branches, and preserve dev. Promotion uses a merge commit, after CI on the actual main-target PR, followed by main push verification and confirmation dev remains at the expected SHA. No destructive enforcement tests, account upgrade, visibility change or repository settings change is authorized. The maintainer approved exception E-M1-01 for unavailable platform enforcement by merging M1 acceptance PR #17; see docs/verification/m1-acceptance.md. A user with write access can bypass procedures, and passing CI is not proof of enforced protection.

## Conditional merge recommendation
A contributor may recommend MERGE WHEN GREEN after reviewing the exact head/base and complete diff, before CI completes. The maintainer can merge that candidate without a second contributor confirmation after both sdk-spike and package-checks pass, the head/base remain unchanged, the PR is mergeable, review conversations are resolved, and the maintainer approves the change. A failure, skipped/missing/cancelled gate, changed head/base or newly identified issue invalidates the recommendation; stop and request review. HOLD means additional evidence is necessary before merging. The contributor must distinguish pending checks from observed PASS and verify the actual candidate and integrated push evidence after merge. Design and milestone decisions remain maintainer-owned; conditional recommendations do not waive those decisions. Main-target promotion additionally requires accepted dev, identical merge-candidate contents and merge-commit promotion with dev preserved; HOLD if pre-merge promotion evidence is missing. This clarifies who may verify checks and when the recommendation may be given, not a change to E-M1-01 or platform enforcement.

## M0 promotion incident
The dev ref disappeared after PR #5 was merged. It was restored at its exact pre-promotion SHA 638f5f2cbda31d2068b21844bfb64b708416466b. Automatic deletion was suspected but not independently established as the cause. The maintainer confirmed disabling automatic head-branch deletion. Verify dev remains present after future promotion. Never use destructive tests to check enforcement; review settings and observed checks safely. See docs/verification/m0-acceptance.md.

## M3 promotion incident

After PR #43, dev again disappeared. On 2026-12-15 the branch listing and direct 404 confirmed absence, despite repository metadata reporting automatic deletion disabled. Cause unknown. With explicit maintainer authorization, dev was recreated at its original accepted SHA 2bcdee6cefd57169f5db03bba1a3973001042cd0; main remained 7fa9b57ceafbf1c26152f5bc5a6725da1eb606b5 with identical tree. See [M3 acceptance](docs/verification/m3-acceptance.md). For each promotion, verify both refs immediately afterward; if dev is absent, stop, confirm the original accepted commit and content, obtain explicit authorization for create-only restoration, verify both refs and document the incident before next milestone. Never overwrite an existing dev or assume automatic deletion caused disappearance.

## Before a PR
Read AGENTS.md, architecture, threat model and current milestone. Record design changes in a dated decision record; keep interfaces versioned. Limit patches to the approved scope. Review the entire diff, including dependencies, deleted files and docs links. Prefer locked reproducible dependencies, inexpensive isolated tests and one consolidated CI run per candidate. Inspect failed job logs before retrying. Never disable required checks, suppress security findings or silently skip tests.

Group related implementation, tests and documentation into coherent deliverables. Split migrations, substantial independent security boundaries, acceptance and promotion when justified by risk; do not reduce verification to reduce PR count.

## PR evidence template
- Objective and milestone/requirement IDs
- Scope and non-goals
- Architecture/contract changes and compatibility
- Security/privacy impact and secret handling
- Verification: exact SHA, environment, fixture version, commands, results and CI links
- Remaining limitations, rollback/recovery and next actions
- MERGE WHEN GREEN or HOLD, exact reviewed head/base and any additional review conditions

## Testing
Both CI jobs use the reviewed and verified runtime/development uv.lock. Use Python 3.12 and uv 0.10.0, sync locked dependencies with --no-install-project, then sync --locked --no-build-isolation to use the reviewed backend. Do not use ad hoc uvx or uv run --with overlays for acceptance checks. Lock changes must be reviewed before tests count as passing. The old M0 requirements file is historical evidence; the SDK probe now runs against the reviewed project graph.

CI must use synthetic models and MCP servers, temporary databases and restricted networking. Live integration testing requires explicit operator approval and disposable test identities/resources. Keep secrets outside logs and artifacts; redact evidence before sharing. Do not modify live ScopeWeaver, other repositories, host infrastructure or unrelated services during tests. Documentation-only checks may be lightweight; substantive contract changes must trigger affected suites once implemented.

## Acceptance
Record PASS, FAIL, SKIPPED, BLOCKED or NOT RUN per gate. Do not promote a milestone based on anecdotal success or a historical run. Maintainer approval and exact-candidate evidence are required. Track deferred work and exceptions with rationale, risk, owner and follow-up.
