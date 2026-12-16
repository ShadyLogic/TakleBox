# Threat model

Status: proposed, not a security assessment of implemented code. Scope: local CLI, provider, MCP transport, integrations, state/secret stores, logs and later scheduler. Assets: host and unrelated services, credentials, approvals, agent identities, state integrity, private data, compute budget and external account effects.

## Trust boundaries
Operator config and reviewed local runtime code are trusted for their intended roles. Models, generated arguments, remote servers/tool metadata/results, chat, retrieved memory and external documents are untrusted. An authenticated MCP server is not automatically trustworthy. Local inference is not proof of privacy when remote tools receive data. In-process plugins and stdio executables are privileged trusted code; isolation is required to limit blast radius.

| ID | Threat | Required controls / verification |
| --- | --- | --- |
| T01 | Indirect prompt injection in tool results/descriptions | Delimit provenance; policy external to prompt; malicious fixture attempts unauthorized dispatch, exfiltration and grant changes |
| T02 | Credential disclosure via prompts, tool args, traces or crash logs | Scoped references, projection, extraction/redaction before storage/context, synthetic canary scans; deny secret egress to other tools |
| T03 | Tool/schema spoofing or namespace collision | Exact namespaced refs, schema digest, allowlists, invalidate approvals on change; collision fixtures |
| T04 | Unauthorized mutations, destructive/public actions | Default deny; explicit grants; effective-action approval, expiry, recheck after transformations; deny erase by default |
| T05 | TOCTOU / confused deputy / cross-agent data | Bind state/config/schema/secret versions; isolate credentials and stores; verify destination; cross-server data policy |
| T06 | Ambiguous failures and duplicate effects | Durable intent, UNKNOWN, reconcile, no blind mutation retry; crash/timeout fixtures |
| T07 | Resource exhaustion / runaway agent | Hard limits on tokens/bytes/time/calls/errors, cancellation, rate limits, bounded parsing and context |
| T08 | Malicious plugin/stdio process or dependency | Pin trusted code, no remote installation, locked dependencies/audits; rootless isolation, read-only mounts, minimal egress |
| T09 | Network SSRF / transport interception | Operator allowlist endpoints, TLS validation for remote, reject unexpected redirects/destinations, restrict egress; no model-selected URLs |
| T10 | Ledger tampering or misleading reporting | Transactional state/event store, provenance, access controls, backup/recovery tests; no claim of tamper-proof storage |
| T11 | Memory poisoning / privacy retention | Agent-scoped memory, untrusted provenance, opt-in, retention/delete, no authority from memory |
| T12 | Operator approval fatigue / misleading UI | Show effective action, target, effect, sanitized args; no blanket destructive approval; bounded sessions |

## Deployment controls (M8)
Rootless container, nonroot UID, minimal capabilities, no host socket/home mounts, dedicated writable state, secrets scoped to service, no inbound listener by default. Allow only configured inference/MCP endpoints; protect loopback inference from remote exposure. Verify isolation with negative tests. Do not weaken host network or unrelated services to make integration work. CI uses no live credentials and minimum permissions.

## Incident response and limitations
Stop new calls, preserve sanitized evidence, identify affected credentials/remote actions, revoke or rotate where supported, reconcile uncertain effects, restore from verified backup if necessary. Never erase external identities or records without owner approval. Raw Phase 0 transcripts contain credentials and must not enter Git. Unknown rotation capability is a blocker for reuse of exposed identity secrets. Redaction cannot guarantee recognition of every arbitrary secret; minimize collection and egress. A malicious trusted plugin, compromised host or dishonest server can defeat some controls; do not advertise sandboxing or exactly-once semantics without evidence.

Inference timing risk: [ADR 0010](../decisions/0010-inference-admission-deadline.md) accepts residual isolated physical computation delay after on-time atomic admission, contingent on enforceable resource limits, cancellation/cleanup and late-result refusal. Expired queued admission, stale/replayed input, unauthorized dispatch and credential exposure remain prohibited. No qualification or host execution yet.
