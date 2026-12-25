# Cost governance evidence (JavaScript)

This offline example uses the shared synthetic `DEV-01` event fixture to exercise
JavaScript's exact pricing assessment and attempt-level reconciliation. It shows a
pre-dispatch denial, a failed provider attempt followed by fallback, a local cache
hit, and a late usage correction that changes coverage from partial to complete.
The output includes the requested and resolved model, the selected card digest,
and the token/rate components used for the modeled amount.

No provider request is made. Policy and provider events in this scenario are
synthetic evidence supplied to the report builder. The modeled subtotal is not an
independent provider invoice, and task correctness remains ungraded.

From the repository root, run:

```bash
node examples/javascript/38-cost-governance-evidence/cost-governance-evidence.mjs
```

To run live offline examples for the other categories, use `02` for a mock-backed
gateway, `06` for PII policy packs, `05` for Inspector traces, `21` for evals, and
`32` through `37` for residency and compliance evidence.
