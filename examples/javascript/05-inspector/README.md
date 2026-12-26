# 05 · Inspector & multi-agent tracing (JavaScript)

Runs a small **orchestrator → researcher/writer** flow through a dev-mode
gateway with the **Inspector** enabled, in plain JavaScript (ESM) — **no API
key, no network** beyond the localhost UI.

```bash
npm install
node inspector.mjs
```

Then open **http://127.0.0.1:7411** while the script waits:

- **Traces** — a waterfall per request: every interceptor span + the provider call
- open a trace — the **PII diff** (original vs redacted, side by side)
- **DAG** — the agent call graph built from `agentId`/`parentTraceId`, with
  subtree cost rollups
- **Sessions** — traces grouped by `sessionId` with per-session totals
- open a trace — **Provider calls** shows each attempt's model version, attempt
  ID, duration, input/output/total tokens, and usage basis. MockProvider labels
  its token counts `estimated-from-text`, so its cost is a diagnostic estimate.
  A provider request ID and HTTP status appear when a real HTTP provider returns
  a recognized response header. MockProvider has neither.
- when a provider requests tools, **Tool requests** shows the call ID, name,
  and argument hash. Raw arguments and application-side execution details are
  not part of this trace.
- **Flow** — one chronological view of model calls and explicitly instrumented
  app-side memory/tool work. This demo records a memory lookup and a tool step
  with counts and IDs only; it does not store their content.

Press Enter in the terminal to exit.

See also: [Inspector guide](../../../docs/inspector.md)
