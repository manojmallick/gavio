# DORA Provider Register (JavaScript)

Builds an observed-provider export for DORA template B_05.01 using the shared
operator-supplied register and Gavio runtime-event JSONL fixture. It verifies
the source register, keeps unobserved providers out of exported provider rows,
and checks the shared cross-SDK digest.

Run with `node dora-provider-register.mjs`.

The generated document is a provider-table input, not a complete DORA register
of information or a compliance determination. See
[`docs/dora-provider-register.md`](../../../docs/dora-provider-register.md).
