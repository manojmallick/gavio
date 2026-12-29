# Inspector

**Added in v0.6.0** · Feature IDs: `F-DX-09` (core) · `F-DX-10` (UI)
**Extended in v0.7.0** · `F-OBS-10` (agent DAG) · `F-DX-11` (replay) · `F-DX-08` (production dashboard) · `F-DX-12` (test-case export)
**Extended in v0.11.0** · `F-COST-01/02/04` (cost attribution, reports, scoped budgets)
**Extended for v3.3.0** · `F-AGT-01` (per-task totals)

The Gavio Inspector is an embedded, zero-dependency dev-time visualizer. While
a request moves through the interceptor chain, the gateway emits span events —
which interceptor fired, in what order, what each one changed, how long each
took, what the provider returned. A bounded ring buffer assembles them into
traces, and a localhost HTTP server renders them in a self-contained web UI at
**http://127.0.0.1:7411**.

It is **off by default** — dev mode does *not* enable it implicitly.

## Enable it

```python
# Python
gw = Gateway.builder().dev_mode(True).inspect(True).build()
```

```typescript
// TypeScript
const gw = new Gateway({ devMode: true, inspect: true })
```

```java
// Java
Gateway gw = Gateway.builder().devMode(true).inspect(true).build();
```

Or without a code change: `GAVIO_INSPECT=1` (plus `GAVIO_INSPECT_PORT` /
`GAVIO_INSPECT_MODE`).

## What you get

- Live trace list (SSE) with status, latency, cost, PII and cache badges
- A waterfall per trace — every interceptor span with duration + the provider call
- Provider-call diagnostics per attempt, including the provider request ID when its response supplies one, usage basis and input/output/total tokens, model version, attempt ID, provider duration, and structured cost assessment with rate-card components when available
- Retry diagnostics with the failed attempt, error type, HTTP status, provider request ID, retry decision, and chosen backoff
- Tool requests returned by the model, with the tool-call ID, tool name, and a hash of the arguments
- Agent Flow — app-side tool, memory, and approval spans joined with model calls by root run
- PII redaction diffs (original vs redacted, side by side)
- Decision records — cache, cost-router, or your own `ctx.inspect(key, value)`
- Pipeline view with ordering lints (e.g. audit registered before pii_guard)
- Cost Intelligence — group spend by tenant, feature, endpoint, user, workflow,
  tool, model, provider, session, agent or middleware chain
- Task totals — aggregate child-agent calls under one root run, including outcome,
  spend, tokens, summed call latency, tool names/counts, and retries

## Capture modes

| Mode | Intended for | Content captured |
|---|---|---|
| `full` | Local dev | Messages, response, diffs (secrets always masked). Outside dev mode requires `unsafe_content_capture_ack`. |
| `redacted` | Staging | Post-redaction content only |
| `metadata` | Production | No content ever — fields structurally absent |

The live Inspector is opt-in and keeps captured traces in its in-process
buffer. Full mode includes message and response content, so restrict access to
the Inspector and use it only where that capture is appropriate. Exported trace
files are outside the live buffer. Their destination and retention policy are
controlled by the application. Metadata audit records remain a separate
surface and do not contain raw prompt or response text.

The server binds `127.0.0.1` by default; non-loopback binds require an
`auth_token` (Bearer). The JSON API (`/api/health`, `/api/pipeline`,
`/api/traces`, `/api/traces/{id}`, `/api/operations`, `/api/stream`) is
identical in all three SDKs — contract in
[`spec/InspectorEvent.schema.json`](../spec/InspectorEvent.schema.json), parity
enforced by [`test-vectors/inspector/`](../test-vectors/inspector/).

Provider request IDs are opaque header values captured from common provider headers
such as `x-request-id` and `request-id`. They are capped at 512 characters and
attached to the matching provider attempt. Retry details contain only error type,
HTTP status, provider request ID, attempt number, retry decision, and delay. They
never include request or response content. `retryCount` continues to mean actual
retries, while `retryCauses` also records a retryable failure that exhausts the
configured attempts.

Provider request IDs are currently collected for built-in JSON HTTP requests.
The built-in HTTP provider adapters do not currently implement streaming. The
available `stream()` implementations use mock providers and make no provider
HTTP request, so there is no streaming HTTP response header to report.

Open a trace and inspect **Provider calls** to debug individual LLM attempts.
The table shows whether usage is provider-reported, estimated from text, or
unavailable, along with input/output/total tokens. When pricing metadata is
present, the assessment includes its status, matched model, rate-card source,
verification state, and input/output cost components. Attempt ID, model version,
and provider duration help correlate retries with provider logs. MockProvider
token counts are estimates, and their cost assessment should be read as a
diagnostic estimate rather than provider billing data.

When a provider returns tool calls, **Tool requests** shows their IDs, names,
and argument hashes. Raw arguments are omitted. Gavio records the model request
at this point, while your application performs the tool execution, so status,
result, and duration are unavailable unless your application records them
separately.

## Agent Flow: tool and memory work

Use the **Flow** tab to see model calls, model-requested tools, and application
operations in one chronological view. The view refreshes while it is open, so
running operation rows update when their spans finish. Application code records
a tool, memory, or approval span explicitly. Gavio does not run or automatically
instrument your tools or memory store.

Use the same root run ID on the operation and on each gateway call. Gateway
calls use `metadata.runId` in JavaScript and Java, or `metadata={"run_id": ...}`
in Python. Then wrap actual app-side work:

```typescript
const span = gw.inspector!.startOperation({
  rootRunId: runId,
  kind: 'memory',
  name: 'context.lookup',
  agentId: 'researcher',
  store: 'briefing-memory',
})
try {
  const records = await memory.search(query)
  span.finish({ status: 'ok', resultCount: records.length, queryTokens: 18 })
} catch (error) {
  span.finish({ status: 'error', errorType: error instanceof Error ? error.name : 'Error' })
  throw error
}
```

Python uses `gw.inspector.start_operation(root_run_id=..., kind=..., name=...)`
and `span.finish("ok", result_count=..., query_tokens=...)`. Java uses
`inspector.startOperation(new InspectorOperationSpan.Start(...))` and finishes
with `new InspectorOperationSpan.Finish(InspectorOperationSpan.Status.OK, ...)`.

`GET /api/operations` lists recent run IDs. Add
`?rootRunId=<id>` to retrieve that run's operation records. The API and Flow
view include status, duration, identifiers, store alias, result/token counts,
cache hit, optional app-reported cost, and error type. They never accept or
store tool arguments, tool results, prompts, or memory text. Operation storage
is bounded to 1,000 recent runs and 100 operations per run in each Inspector
process; it is in-memory and is cleared when that process exits.

## Agentic & production mode (v0.7.0)

- **Agent call graphs & sessions** (`F-OBS-10`) — `GET /api/dag?root=|session_id=`
  builds the multi-agent DAG from `parent_trace_id`/`agent_id` with subtree
  cost/latency/status rollups; `GET /api/sessions` aggregates per session.
  DAG and Sessions tabs in the UI.
- **Trace replay & edit-resend** (`F-DX-11`) — `POST /api/replay` re-fires a
  captured request through the live gateway (full chain, never bypassed),
  optionally with edited messages/model. `full` mode only — 403 otherwise.
- **RED stats** — `GET /api/stats?group_by=&since=`: rate, error %, latency
  p50/p95/p99, tokens, cost, average cost/request, retry count, retry overhead,
  cache hit-rate, cache savings, PII counts and drift counts. `group_by` accepts
  `provider`, `model`, `agent_id`, `session_id`, `feature`, `tenant`, `user`,
  `endpoint`, `environment`, `workflow`, `tool`, or `middleware_chain`.
- **Cost report** (`F-COST-02`) — `GET /api/cost-report?group_by=&since=`
  returns the same aggregate shape as stats plus `topSpend` lists for every
  supported cost dimension and a `tasks` array.
- **Task records** (`F-AGT-01`) — `GET /api/tasks` and the Tasks tab return one
  content-free [`TaskRecord`](../spec/TaskRecord.schema.json) per root run. Pass
  `metadata.runId` (also `run_id` in Python) to group a task across processes;
  otherwise calls are grouped using their `parentTraceId` chain, with standalone
  calls using their own trace id. Old JSONL records without a root id are
  grouped from parent links when available.
- **Task outcome and totals** — `ok` means every call succeeded; `running` means
  at least one call is still open; a mix of successful and failed/blocked calls
  is `partial_error`; failed-only tasks are `error` or `blocked`. Cost and token
  totals sum each recorded call; latency sums per-call durations and can exceed
  wall time when agents run in parallel. Tool arguments and prompt/response
  content are never included in a TaskRecord. Retry count records retries from
  Gavio's retry policy.
- **Persisted cost report** — `gavio cost report --audit audit.jsonl` includes
  the same task array. New audit JSONL records include root run id, outcome, and
  retry count; the fields are optional so older records remain readable and
  older hash-chain inputs are unchanged.
- **Persisted cost attribution (v4.1.0)** — the default `AuditRecord`
  still does not store `costDimensions`, and `gavio cost report --audit` keeps
  its existing input and output contract. The optional Python CLI form
  `gavio cost report --events runtime-events.jsonl --group-by tenant` reads the
  existing runtime-event JSONL format and emits the versioned
  [`CostAttributionReport`](../spec/CostAttributionReport.schema.json). The
  Python, JavaScript and Java Inspector packages expose the same report builder.
  It keeps missing values as `null`, groups provider/model cost by dispatched
  attempt, and reports replay, conflict, unknown usage, retry, refusal and cache
  evidence separately. Amounts cover only the supplied event window and are
  modeled usage, not an invoice. `--events` does not enable export; protect the
  file because cost dimensions can be pseudonymous identifiers. The JSONL
  exporter is metadata-only by default; configuring it to retain content-bearing
  fields can write prompt or response content. Issue [#119](https://github.com/manojmallick/gavio/issues/119)
  remains open for its separate schema and persistence decision.
- **Attempt-level cost reconciliation (v4 work in progress)** — `GET /api/cost-reconciliation?taskId=<root-run-id>`
  combines `provider.call.start` and `provider.call.end` by stable attempt ID,
  deduplicates identical replayed event IDs, marks a reused ID with a changed
  provider-start or provider-end payload as a conflict, keeps unresolved usage
  visible, and reconciles a later assessment against the same attempt. Amounts
  are decimal strings partitioned by currency. `coverage` describes only the
  supplied Inspector event window, identified by
  `evidenceScope: supplied-event-window`. A
  `complete` result means that every dispatched attempt in that window has a
  priced or explicitly free assessment. It does not show that the full task
  lifetime was retained or that the provider invoice matches. The response keeps
  each attempt's card digest, requested model, resolution source, usage and rate
  components when those fields exist. It keeps `independentBillStatus:
  unavailable` and `taskCorrectness: ungraded` unless a separate source supplies
  those facts.
- **Structured cost assessment** — successful provider responses attach a
  `gavioCostAssessment` to the provider-call and trace-end event. The assessment
  includes status, currency, exact modeled amount, selected rate-card identity,
  canonical card digest, resolution provenance, requested and resolved model,
  valuation window, per-component token counts and rates, source, verification
  label, and normalized token/cache breakdown. Unknown model prices and cache
  prices remain unknown instead of being treated as zero.
  Legacy numeric pricing methods remain available for compatibility.
- **Cost evidence demo** — [example 38](../examples/python/38-cost-governance-evidence/)
  runs the same shared synthetic event fixture in Python, JavaScript, and Java.
  It shows a guardrail stop before provider dispatch, a failed call followed by
  provider fallback, a local cache hit, and a late usage assessment. It needs no
  provider key and is not an external billing or compliance validation.
- **Persisted attribution demo** — [example 42](../examples/python/42-cost-attribution-report/)
  groups a shared synthetic runtime-event fixture by the provider attempt that
  ran and shows exact fallback totals. The released v4.1.0 report uses synthetic data and does not validate
  provider invoices.
- **Export as test case** (`F-DX-12`) —
  `GET /api/traces/{id}/export?format=test-vector|testkit-py|testkit-java|testkit-js`;
  PII values replaced with synthetic fixtures before export.
- **Cost simulator** — `GET /api/simulate-cost?trace_id=&model=` recosts a
  trace under a different model via the pricing table.
- **Read-only dashboard** (`F-DX-08`, Python CLI) — write audits with
  `AuditInterceptor(sink=JsonlSink("audit.jsonl"), hash_chain=True)`, then
  `gavio inspect --store audit.jsonl` serves the metadata-mode dashboard with
  search-by-content-hash (`/api/traces?q=`) and the hash-chain verifier
  (`/api/chain/verify`, `F-OBS-02` surfaced) — no gateway, no content, no replay.

Fleet extras: a prebuilt [Grafana dashboard](./grafana/gavio-dashboard.json)
over the Prometheus metrics and the
[InspectorEvent → OpenTelemetry mapping](./otel-mapping.md).

## Cost Attribution (v0.11.0)

Requests can carry attribution metadata without adding new constructor fields:

```json
{
  "metadata": {
    "costDimensions": {
      "tenant": "acme",
      "feature": "claims",
      "endpoint": "/chat",
      "environment": "prod",
      "workflow": "triage",
      "tool": "search"
    }
  }
}
```

Flat aliases are accepted too (`tenant`, `tenantId`, `feature_id`, `user_id`,
`env`, `route`, etc.). The Inspector copies only scalar labels into
`trace.start.data.costDimensions`; prompt and response content never enter
metadata mode.
