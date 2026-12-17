# ADR 0011 — Independent synthetic worker owner

2026-12-17. Proposed for M5.2a review. [ADR 0010](0010-inference-admission-deadline.md) controls admission and late computation. No live qualification or native provider selection is implied.

The trusted service main owns the incident lease, direct child, leaf and sole CleanupSupervisor. Unchanged synchronous fixture factories continue to use their local supervisor. A managed lease supplies a stop request and terminal waiter instead. The executor closes result acceptance before requesting stop. Only the service may signal the direct child, kill the pinned leaf and present evidence for incident resolution. The user manager enforces outer limits and handles owner failure. It cannot produce a CLEAN receipt.

## Private control protocol TB1

Use an unnamed Unix sequenced-packet pair forwarded through standard input of the exact transient unit. The executor retains one endpoint. The owner issues one fresh random 16-byte challenge at a time. The executor event loop answers with that challenge and its monotonic sample. Reject stale, repeated, unsolicited or future samples. Credit heartbeat lifetime from the bounded sample, never extend work or session time. The service polls independently of the executor and the payload. All integers below are unsigned, eight bytes, big endian.

| Prefix | Direction and body |
| --- | --- |
| TB1? | Owner to executor, challenge |
| TB1! | Executor to owner, challenge and time |
| TB1R | Owner to executor, 32-byte incarnation, bracketed sandbox time and exactly one SCM_RIGHTS Unix stream endpoint |
| TB1F | Owner to executor, incarnation and monotonic timestamp immediately before the terminal disposal stall. Allowed once only for that case after READY. Permanently disqualifies the result. |
| TB1S | Executor to owner, original stop time |
| TB1C or TB1X | Owner to executor, incarnation, cleanup deadline and seven counters. C acknowledges requested disposal. X cannot release a result. |

The owner creates a distinct worker stream. It retains an abort duplicate, verifies attachment and a live heartbeat before releasing the gate, then transfers the endpoint only after isolation and clock assertions. The executor uses the existing PrivateChannel and v1 bounded admission frames directly. This avoids an extra relay queue. A blocked data socket cannot block the control loop. The worker inherits neither the lifetime channel nor manager access. The fixed payload validates the initial canonical prepare binding and uses semantic_worker and AdmissionGate. Its byte-count renderer and fixed output have no native meaning.

The parent requires a matching timely receipt, control EOF, zero launcher exit, verified unit and cgroup disappearance, and an empty original directory before returning CLEAN. It still checks caller cancellation, result ticket and the original deadline before parsing. Failed acquisition, lost receipt or ambiguous cleanup poisons reuse. The owner may have independently established physical cleanup despite a rejected result.

## Acquisition and close

The factory retains a shielded subprocess creation task with its own stdin lifetime. On a failed handoff the executor closes the lifetime endpoint immediately. A late launcher therefore cannot obtain its first release heartbeat. The factory observes the handle, launcher exit and scope collection within the earliest of the original work deadline plus reserve, cancellation plus five seconds and remaining boot allowance. Even a successful observation leaves acquisition blocked. A late handle stays tracked while the loop lives. Loss of the loop, an unreturned handle or incomplete observation cannot establish cleanup. The executor never signals the worker.

Concurrent close invalidates the session synchronously and cancels pending acquisition once. All close callers join the accounting task through handoff or failed-handoff disposal. A completed lease that raced cancellation is adopted for disposal only. Cancellation of a waiter cannot cancel the join. The asynchronous factory remains trusted to perform bounded partial cleanup. No retry or fresh time allowance follows cancellation.

## Limits and trust

C1 retains its original fixed properties. Longer experiments require a two-second manager watchdog with main-only notification and kill on watchdog failure. The worker receives an empty environment. BOOTTIME is capped from run creation across acquisitions. A delayed or suspended owner cannot claim timely cleanup on return from an expired session. The first implementation uses a fixed synthetic workload only. No arbitrary commands, native binding, service registration, new dependencies, recovery path or ledger changes.

This assumes a trusted same-user manager, operator, immutable reviewed installation and private reliable storage. Manager descriptor forwarding, runtime property formats, actual scheduling, kernel enforcement, service fallback and observed timing require [host qualification](../verification/m5-worker-containment.md). An unresponsive kernel or hostile host remains outside the guarantee.

### Manager fallback and original bounds

The manager's startup and watchdog timers are relative to service activity. Before trusted Python runs, only the manager can act. The owner checks the absolute spec before its first notification and again around scope and worker creation. Blocking startup does not get a background heartbeat. The gated worker requires a fresh executor response after owner watchdog initialization.

During work and disposal the owner polls before considering a watchdog send. On the long and full profiles, send only with more than 2.25 seconds left on every applicable bound, allowing the two-second manager interval and 250 ms margin. Include BOOTTIME, the original session, work plus reserve and any earlier cleanup deadline. An earlier cancellation can shorten that horizon. Suppressing later sends cannot recall a queued datagram. A healthy slow cleanup can lose the manager race and must then fail closed.

The implementation bounds acceptance and decisions to renew. It cannot bound scheduling between a check and send, manager processing, kernel teardown or collection. Neither RuntimeMaxSec nor notification success establishes physical cleanup by the original session ceiling. Require independently timed host observations of each case and manager evidence for attribution. An observed stall failure remains unresolved even if the manager collects the unit promptly.
