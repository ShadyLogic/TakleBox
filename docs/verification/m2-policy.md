# M2.2 immutable actions and trusted policy

Status: merged and verified via PR #21. R04 partial implementation; R05 action identity foundation. Exact candidate and integration CI PASS.

Baseline PR #20 head 7c2c6f8a2acb61169f77a1c53e678d5a05f2dae2 passed [CI 49406260637](https://github.com/ShadyLogic/TakleBox/actions/runs/49406260637); integrated dev 0f927a08a482ddb2174b36c76b8c9de1e0b1bd9e passed [CI 49406422171](https://github.com/ShadyLogic/TakleBox/actions/runs/49406422171). Both jobs passed; zero file differences.

## Contract

core/policy.py defines frozen ActionScope, PolicyGrant, EffectiveAction and PolicySnapshot. Scope binds trusted actor, agent, run and config/policy/integration/state version identities and exact registry fingerprint. A versioned canonical digest includes grant contents (not merely the caller's policy version), destination, action/call ID, arguments, exact ToolRef, local effect classification and a reserved empty v1 secret-reference binding. No actual secret references or values are accepted. Digests are local fingerprints, not signatures or authentication. IDs and version strings are caller-owned, nonblank and bounded. Registry fingerprint includes exact aliases/refs and digests of descriptions/annotations plus advisory effect; metadata can invalidate freshness, but never grants permission.

PolicySnapshot is immutable and defaults to zero grants. Each exact server/tool/schema plus opaque operator-owned destination identity must match a single reviewed grant; duplicate tool/destination entries are rejected. A grant explicitly classifies trusted effect as read-only, mutation, public write, unknown or destructive, independently of ToolDescriptor.effect, remote annotations, descriptions or model text. Only read-only grants expressly allowing noninteractive execution return ALLOW. Other read-only, mutation, public write and explicitly granted unknown effects return APPROVAL_REQUIRED. Destructive effects always DENY. Missing grant, stale scope/registry/policy, mismatched local effect or invalid effective arguments deny. Unknown effects without an explicit grant deny. There is no approval override of a denial.

prepare resolves an alias and validates projected and effective arguments separately using the shared M2.1 validator. It selects classification from the local grant, not the proposal. evaluate checks the current trusted context, exact grant, classification and final effective schema independently. This module performs no network I/O, never dispatches and cannot authenticate the supplied local actor/version/destination identifiers. The future executor must own those identities, re-read current policy/context before dispatch, bind a configured transport to the destination and enforce unique action/call IDs. M2.3 adds single-use approvals; M2.5 composes the controlled pipeline. The existing M1 fixture engine remains unchanged and fixture-only.

## Verification

| Gate | Expected evidence | Status |
| --- | --- | --- |
| Default deny | Empty grants, wrong server/tool/alias/destination; no advisory authority | PASS |
| Trusted effects | Explicit read bypass only; all other permitted effects require approval; destructive denial; forged classification denied | PASS |
| Freshness | Changed actor/agent/run/config/state/policy/integration, grant contents, schema or registry metadata deny | PASS |
| Action identity | Canonical equivalent arguments hash equally; changes alter digest; frozen value objects | PASS |
| Validation | Invalid proposals and altered effective arguments rejected | PASS |
| Regression | Existing locked SDK and package checks | PASS |

Final receipt: PR #21 head 7b2c976f07c9acf90af452ae96847b3584872cc0 [CI 49406994233](https://github.com/ShadyLogic/TakleBox/actions/runs/49406994233) PASS; integrated dev f460edee588d8f0064f83c266e4ac3d01aa50066 [CI 49407140777](https://github.com/ShadyLogic/TakleBox/actions/runs/49407140777) PASS. Both jobs completed successfully; zero file differences. GitHub-hosted Ubuntu, Python 3.12, uv 0.10.0, committed lock; no dependency changes. No real services, credential handling, external writes, approval consumption, durable state or security claims. Next M2.3 approval binding and verification.
