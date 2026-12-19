# TaskRecord aggregation (JavaScript)

Shows a planner and two child agents grouped by `metadata.runId`, prints the
content-free totals, and opens the Inspector Tasks tab.

From the repository root, build the local SDK if needed, then run:

```bash
cd packages/gavio-js
npm ci
npm run build
cd ../../examples/javascript/31-task-record
npm ci
npm start
```

Press Enter to stop the Inspector. The example uses the mock provider and needs
no API key.
