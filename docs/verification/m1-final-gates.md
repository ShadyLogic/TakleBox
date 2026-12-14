# M1.8 final verification gates

Status: in progress; acceptance NOT RUN. No live inference or real service execution is authorized by this milestone.

## Gate register

| Gate | Status | Evidence or remaining action |
| --- | --- | --- |
| M1.1-M1.7 integrated components | PASS | Individual verification receipts; exact CLI integration c3a248dd, run 49400640713 |
| M1.8a transport edge cases | NOT RUN | Candidate adds actual loopback wire tests for independent endpoints, same-origin path and cross-origin redirects, in-flight timeout and cancellation |
| Runtime dependency lock | PASS | M1.5b checksum-verified 36-entry lock, hash-checked install and audits; subsequent CI green |
| M1.8b development dependencies | NOT RUN | Pin development tools in reviewed lock, verify locked install and all CI checks, inventory/audit applicable dependencies; distinguish historical M0 compatibility probe from runtime lock |
| Repository protection and required checks | BLOCKED | Connector exposes no ruleset or branch-protection read endpoint; maintainer must inspect settings and authorize any changes. Do not test protections destructively |
| Final M1 acceptance | NOT RUN | Exact final candidate and integrated dev evidence plus maintainer approval; promote via reviewed merge-commit PR only |

## M1.8a scope

Extend existing real loopback HTTP synthetic fixtures. Use distinct ephemeral port endpoints and assert both call logs, not just different namespaces on one endpoint. A 307 redirect to an alternate path or another loopback origin must fail without reaching either unintended destination. Use synchronization events to hold a real in-flight tools/call, observe receipt, then assert timeout classification or task cancellation, cleared snapshot, no subsequent stale dispatch and exactly one wire call. Release held requests in cleanup. No runtime code, dependencies or CI security changes in this candidate. Local execution, lint and type checks NOT RUN; exact candidate CI required.

## Decisions and limitations

Split regression tests from development lock migration to isolate failures; do not treat the acceptance register as passed until all gates are evidenced or explicitly excepted by the maintainer. Timeout/cancellation tests establish client behavior only, not remote rollback or proof of no effect. Redirect tests establish the tested endpoint boundary, not production SSRF protection. No complete inbound JSON byte limit, persistent session semantics, modern protocol negotiation, actual domain effect verification, production policy, secrets or recovery guarantees. No live model, GPU or service validation required for the stated synthetic M1 exit.
