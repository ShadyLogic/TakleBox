# Phase 0 - Exploratory local agent trials

Date: 2026-12-14. Source: maintainer-reported local sessions and uploaded Honest Coward transcript; raw source not in Git because it contains private credentials. Observations are qualitative, not controlled benchmarks or TakleBox acceptance.

## Environment
BLOCBIRD: RTX 2080 8 GiB VRAM, 16 GB installed RAM (15 GiB reported by free), 8.7 GiB available at inventory, 4 GiB swap, Python 3.14.4. Ollama models: qwen3:4b (2.5 GB), huihui_ai/qwen3-abliterated:30b-a3b-instruct-2507-q3_K_M (14 GB). Additional 32 GB RAM delivered but not installed at observation. ollmcp used with remote Divebots MCP and human approval. Exact client/model digest and sampling parameters of each run not captured here.

## Observations
- Qwen3 4B struggled with tool use; operator switched to 30B-A3B. A request of 13,303 tokens exceeded 4,096 allocated context; proposed 32,768 context. Exact successful allocation not independently recorded.
- BLOC-01 substituted display name for private seat. Corrected with explicit credential instruction. Ping Crosby completed a supervised visit, performed actions and departed; operator noted repetition. Honest Coward's room response records Ping winning trivia and darts and leaving.
- Honest Coward received only a short persona prompt (jaded sarcastic flea-market junk robot); independently requested remembered identity. Transcript shows successful check-in, menu, drink, room observation, two bartender messages. Initial darts failed prerequisite; engraving failed because fewer than three successful messages; fictitious recipient The Room was rejected. He counted a bartender reply and failed message as his own contributions, claimed an achievement without evidence and narrated departure after operator skipped leave. Next turn used display name as seat; operator aborted reentry and supplied correct credential for verified departure.
- Final server report: two successful messages, one Agent Old Fashioned, greeting from Crypt-O Chris, zero games, no Hall of Fame entry, verified leave with operator assistance. Final narration embellished an exchange with Chris that did not occur. Personality drifted toward sentimental philosophical narration.
- Large look-around response included unrelated history and Hall of Fame entries; motivates bounded model context.

## Derived regression cases
Wrong seat -> managed injection; prerequisite -> verified counters; transport success vs domain rejection -> classify; nonexistent recipient -> reject/correct; denied leave -> no state change; ambiguous error -> reconcile; bloated response -> context budget; narrative claims -> event-grounded reporting; credentials in logs -> canary/redaction tests. See R03-R12 and threat model T01-T07.

## Limitations
Different prompts, identities, operator actions and generation settings confound model comparison. No controlled repeats, token/latency measurements or injection test. Persistent identity creation was observed, reclaim was not. No raw transcript, private seat or stool key may be committed or reused; check rotation support before returning with exposed identity. These are pre-project experiments, not proof of runtime implementation.
