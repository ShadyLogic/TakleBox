# M1.3 configuration candidate

Status: local parser preflight PASS; exact candidate dependency lock and CI pending. M1.3 is not complete until the generated lock is reviewed, committed and both CI jobs pass.

## Scope

Version 1 YAML, immutable typed config, synthetic example, strict supported fields, no secret-bearing options or environment substitution. Bounded parsing, rejection of aliases/anchors, duplicate keys, unsafe tags, multiple documents, invalid grants, endpoint credential/query/fragment, nonfinite/bad options and traversal paths. Defaults: no servers or grants, required approval, limited budgets. Only Ollama and Streamable HTTP are recognized in this slice. Parser does not resolve credentials, load referenced personalities, authorize actions, open connections or execute tools. read_only grants must not be treated as proof of effect. Full destination/redirect enforcement, DNS and egress isolation, real policy, secure personality file containment, credential handling and CLI validation remain future work.

## Dependency and CI

Use PyYAML 6.0.3, the version installed in the isolated preflight environment, not a claim of newest or vulnerability-free. Type stubs types-PyYAML 6.0.12.20261103 are pinned for mypy. Python 3.12 target remains. Local uv 0.10.0 could not resolve PyYAML offline (no cached registry entry) or reach PyPI (DNS failure). Do not hand-write hashes or disable locked installs. Candidate retains the previous lock pending CI: package-checks must fail if uv lock --check fails; it emits an actual uv-generated candidate between BEGIN_TAKLEBOX_LOCK and END_TAKLEBOX_LOCK markers. Review that output and commit it in the same PR, then rerun all checks. Failure is expected only at this explicit preparation gate; no merge on red. The generator does not modify Git, upload credentials or grant write permissions. Added runtime hash export/audit and clean wheel config import; complete dev tooling lock remains M1 follow-up. Review PyYAML license metadata/obligations and audit output before accepting.

## Evidence

Local preflight in Python 3.13.5 / installed PyYAML 6.0.3 / pytest 9.0.2: 9 configuration tests and 27 subtests passed on source workspace before final formatting-only edits. No network calls or live service. Exact candidate Python 3.12, Ruff, mypy, lock, audit, wheel installation and existing regressions NOT RUN at authoring. No claim of production security. Tests intentionally use synthetic credentials/addresses.

## Next gates

Commit the reviewed generated lock, verify CI on the new head, review and merge, verify exact integrated dev. M1.4 Ollama adapter follows. No live tools or credentials.
