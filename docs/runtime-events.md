# Runtime Events

Feature ID: `F-EXP-01`
Since: `1.1.0`

Gavio runtime events are the public export surface for request execution. They
reuse the existing `InspectorEvent` envelope so the Inspector, JSONL exporters,
OpenTelemetry span exporters, tests, and integration recipes all share one
event stream.

The default export mode is metadata-only. Runtime exporters remove
content-bearing fields before writing events:

- `messages`
- `content`
- `diff`

This keeps trace IDs, timings, provider/model metadata, interceptor decisions,
costs, token usage, cache state, PII entity types, and governance signals while
avoiding raw prompt/response export by default.

## Event Envelope

The canonical schema is [`spec/GavioRuntimeEvent.schema.json`](../spec/GavioRuntimeEvent.schema.json),
which aliases the [`InspectorEvent`](../spec/InspectorEvent.schema.json) wire
format.

```json
{
  "schemaVersion": "1.0",
  "eventId": "018f...",
  "traceId": "018f...",
  "type": "provider.call.end",
  "tNs": 812341,
  "seq": 2,
  "data": {
    "durationUs": 812,
    "status": "ok",
    "attempt": 1,
    "modelVersion": "mock-1",
    "usage": {
      "promptTokens": 12,
      "completionTokens": 18,
      "totalTokens": 30
    },
    "costUsd": 0.0001
  }
}
```

## Event Types

| Type | Purpose |
|---|---|
| `trace.start` | Request started; provider, model, session, agent, parent trace, cost dimensions |
| `interceptor.before.start` | Pre-call interceptor entered |
| `interceptor.before.end` | Pre-call interceptor completed; includes mutation and decision metadata |
| `provider.call.start` | Provider attempt started |
| `provider.call.end` | Provider attempt completed or failed |
| `interceptor.after.start` | Post-call interceptor entered |
| `interceptor.after.end` | Post-call interceptor completed |
| `governance.event` | Mid-trace governance signal, such as budget or drift |
| `trace.error` | Request failed |
| `trace.end` | Request ended with status, cost, cache, PII entity types, and interceptor list |

## Python

```python
from gavio import Gateway, JsonlRuntimeExporter

gw = (
    Gateway.builder()
    .dev_mode(True)
    .exporter(JsonlRuntimeExporter("runtime-events.jsonl"))
    .build()
)

await gw.complete(messages=[{"role": "user", "content": "hello"}])
```

Adding an exporter enables metadata-mode runtime events and does not start the
Inspector HTTP server unless `.inspect(...)` is also configured.

## JavaScript

```typescript
import { Gateway, jsonlRuntimeExporter } from 'gavio'

const gw = new Gateway({
  devMode: true,
  exporters: [jsonlRuntimeExporter({ path: 'runtime-events.jsonl' })],
})

await gw.complete({ messages: [{ role: 'user', content: 'hello' }] })
```

## Java

```java
Gateway gateway = Gateway.builder()
    .devMode(true)
    .exporter(new JsonlRuntimeExporter(Path.of("runtime-events.jsonl")))
    .build();

gateway.complete(List.of(Message.of("user", "hello"))).join();
```

## Privacy Boundary

The JSONL exporters strip content-bearing keys even when the local Inspector is
configured in `full` mode. This lets a developer inspect content locally while
keeping exported event files metadata-only.

Use content capture only for local debugging or explicitly controlled internal
tooling. Runtime events are designed so production integrations do not need raw
prompt or response text.

## OpenTelemetry Span Export

`1.3.0` adds the dependency-light OTel bridge (`F-OBS-07`). It consumes the same
runtime event stream and emits OpenTelemetry-style span JSON without making
OpenTelemetry SDKs mandatory core dependencies.

```python
from gavio import Gateway, OtelSpanExporter

gw = Gateway.builder().exporter(OtelSpanExporter("otel-spans.jsonl")).build()
```

```typescript
import { Gateway, otelSpanExporter } from 'gavio'

const gw = new Gateway({
  exporters: [otelSpanExporter({ path: 'otel-spans.jsonl', serviceName: 'api' })],
})
```

```java
Gateway gateway = Gateway.builder()
    .exporter(new OtelSpanExporter(Path.of("otel-spans.jsonl"), "api"))
    .build();
```

Python also includes a conversion command for existing runtime-event JSONL:

```bash
gavio events convert --from runtime-events.jsonl --to otel-json --service-name api
```

The mapping is documented in [OTel mapping](./otel-mapping.md), and the emitted
span shape is covered by [`spec/GavioOtelSpan.schema.json`](../spec/GavioOtelSpan.schema.json)
plus shared [`test-vectors/otel/spans.json`](../test-vectors/otel/spans.json).

Runtime-event JSONL can preserve allowlisted `costDimensions` and per-attempt
cost assessments. The default audit record remains separate and does not store
those dimensions. The existing `gavio cost report --audit` command continues to
read audit records or per-trace summaries. The optional Python CLI command below
reads an existing runtime-event JSONL file and emits Cost Attribution v1:

```bash
gavio cost report --events runtime-events.jsonl --group-by tenant --pretty
```

`--events` requires event schema version `1.0` and `--group-by`. The report
groups provider and model spend by each dispatched attempt; tenant, feature,
user, endpoint, environment, workflow and tool use `trace.start.data.costDimensions`;
agent and session use their `trace.start` fields; and `middleware_chain` uses
the `trace.end.data.interceptorsFired` list. Missing group values stay `null`,
so they cannot collide with a supplied value such as `unknown`. The report
keeps known unassigned amounts, unknown attempts, conflicting attempts,
replayed deliveries, retries, pre-dispatch refusals and cache hits visible.
Exact known totals stay partitioned by currency. `--since` keeps whole traces
whose `trace.start.data.wallTimeUtc` is at or after the cutoff.

Identical deliveries with the same `eventId` count once. A reused ID with a
changed payload is reported as a conflict; identifiable affected attempt
amounts are excluded from known subtotals. The report covers only the supplied
event window and does not establish invoice amounts, full task history or task
correctness. Budget policies and forecasts remain available through `--audit`,
not `--events`. The report format is specified in
[`CostAttributionReport.schema.json`](../spec/CostAttributionReport.schema.json).

Reading an event file does not enable export. Protect the file and its
retention because cost dimensions can include pseudonymous identifiers. The
JSONL exporter is metadata-only by default; configuring it to retain
content-bearing fields can also write prompt or response content. The new
persisted grouped path is under review in [issue #119](https://github.com/manojmallick/gavio/issues/119).
