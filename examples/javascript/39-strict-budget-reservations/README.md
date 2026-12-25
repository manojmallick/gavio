# Strict budget reservations (JavaScript)

This offline example checks a process-local admission race and then runs one
mock-backed `Gateway` request through `StrictBudgetPolicy`. Three USD 0.30
reservations fit under the synthetic USD 1.00 cap. After settling them at USD
0.20 each, another USD 0.30 reservation fits.

The Gateway portion uses a synthetic rate card and a caller-supplied USD 0.01
upper bound for one bounded chat operation. The callback rejects any prompt
other than the fixed fixture, unknown models, images, large output limits, and
tool calls. A fixed synthetic 10-input/5-output usage
fixture makes the modeled settlement identical across SDKs. The example does
not validate real provider fees or invoices.

The in-memory store is atomic in one JavaScript isolate. Its state is lost at
process exit, and Node worker isolates cannot share it.

From the repository root, run:

```bash
node examples/javascript/39-strict-budget-reservations/strict-budget-reservations.mjs
```
