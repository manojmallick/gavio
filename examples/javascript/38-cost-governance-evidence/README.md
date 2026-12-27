# Cost governance evidence (JavaScript)

This offline example uses the shared synthetic `DEV-01` event fixture to exercise
JavaScript's exact pricing assessment and attempt-level reconciliation. It shows
six requests, a failed provider attempt followed by fallback, a local cache hit, a
pre-dispatch refusal, an unresolved dispatched attempt, a late usage correction,
and replay of the same correction.

The card is explicitly fictional. Its USD rates per million tokens are 2 for
uncached input, 0.5 for cache reads, 4 for cache writes, and 8 for output. No
provider request is made. The modeled subtotal comes from the example's rate
card and has no corresponding provider invoice. Task correctness remains ungraded.

From the repository root, run:

```bash
node examples/javascript/38-cost-governance-evidence/cost-governance-evidence.mjs
```

Expected summary:

```text
DEV-01 rates are fictional USD per 1M tokens. Uncached input 2, cache reads 0.5, cache writes 4, output 8.
These values are invented for this deterministic example.
Before correction, 6 requests, 5 provider attempts, 1 retry, 1 local cache hit, and 1 refusal before dispatch.
Known modeled subtotal is 0.009460000000 USD with PARTIAL coverage.
Unresolved attempt trace-r6:1 is A5. Reason final-provider-usage-unavailable.
R5 was refused because unlisted-model has no rate entry. It caused no provider dispatch or charge. Model price remains unresolved.
Retry attempt trace-r3:1 ended with error at 0.000200000000 USD. Attempt trace-r3:2 succeeded at 0.001400000000 USD.
Late A5 usage adds 0.000280000000 USD for 100 uncached input tokens and 10 output tokens.
Corrected modeled subtotal is 0.009740000000 USD with COMPLETE coverage.
Replaying the same late event keeps the total at 0.009740000000 USD.
Evidence boundaries remain. Independent provider bill status is unavailable and task correctness is ungraded.
```

This deterministic self-test does not measure usability. No participant results
were collected. The proposed six-person study remains unmeasured.

To run live offline examples for the other categories, use `02` for a mock-backed
gateway, `06` for PII policy packs, `05` for Inspector traces, `21` for evals, and
`32` through `37` for residency and compliance evidence.
