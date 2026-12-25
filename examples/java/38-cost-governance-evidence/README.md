# Cost governance evidence (Java)

This offline example builds the same synthetic `DEV-01` scenario used by the
shared Python and JavaScript fixture. It exercises Java's exact pricing assessment
and attempt-level reconciliation, including a pre-dispatch denial, provider
fallback, local cache hit, and late usage correction.
The output includes the requested and resolved model, the selected card digest,
and the token/rate components used for the modeled amount.

No provider request is made. Policy and provider events in this scenario are
synthetic evidence supplied to the report builder. The modeled subtotal is not an
independent provider invoice, and task correctness remains ungraded.

From this directory, run `mvn compile exec:java`. Other category examples are `02`
for a mock-backed gateway, `06` for PII policy packs, `05` for Inspector traces,
`21` for evals, and `32` through `37` for residency and compliance evidence.
