# Task records and per-agent task budgets (JavaScript)

Shows a planner and coder with separate `$0.03` budgets inside one `metadata.runId`.
The planner's third call is blocked when its estimated spend would exceed its cap; the
coder's separate budget still allows its call. Prints each agent's spend and
the content-free task totals, then opens the Inspector Tasks tab.

From the repository root, build the local SDK if needed, then run:

```bash
cd packages/gavio-js
npm ci
npm run build
cd ../../examples/javascript/31-task-record
npm ci
npm start
```

Press Enter to stop the Inspector. The example uses a locally priced mock
provider and needs no API key.
