# Integrations

Since: `1.9.0`

Use Gavio as the embedded runtime governance layer beside the tools teams
already use.

```text
Application
  -> Gavio embedded runtime
  -> gateway / provider / framework
  -> observability, eval, and security tools through runtime events
```

| Tool | Category | Let that tool own | Let Gavio own | Export |
|---|---|---|---|---|
| LiteLLM | gateway | Proxy, virtual keys, provider routing | App PII/policy, audit hashes, cost labels | JSONL, OTel |
| Portkey | gateway | Gateway config, org controls, routing | Embedded policy, interceptor facts, audit | JSONL, OTel |
| Helicone | gateway observability | Gateway analytics and prompt workflows | Local runtime controls and privacy-safe labels | JSONL |
| Langfuse | observability | Traces, prompts, eval datasets, review loops | Runtime facts and policy/audit context | JSONL |
| OpenLIT | observability | OTel-native dashboards and APM correlation | Runtime event source and span attributes | OTel |
| promptfoo | eval | Eval suites, red-team tests, CI gates | Runtime assertions and safe eval reports | JSONL |
| LangChain | framework | Chains, agents, tools, memory | Governed model calls and tool validation | JSONL, OTel |
| LangGraph | framework | Graph state, nodes, checkpoints | Per-node labels and replay evidence | JSONL, OTel |
| Vercel AI SDK | framework | Streaming UX, server actions, provider APIs | Gavio-routed generate calls, policy, usage and trace metadata | JSONL, OTel |
| LlamaIndex | framework | Query and agent orchestration, retrieval and memory abstractions | Metadata-only LLM, query, retrieval, and tool event summaries | JSONL, OTel |
| OpenAI SDK | provider SDK | Provider-specific APIs, files, assistants | Governed chat shim, policy, audit/export | JSONL, OTel |
| Spring AI | framework | `ChatModel`, provider clients, tool callbacks | PII and governance checks, residency, audit and response metadata | JSONL, OTel |

Use the SDK catalog helpers to keep labels consistent:

```python
from gavio import integration_metadata

metadata = integration_metadata(
    "litellm",
    tenant="acme",
    feature="support-chat",
    environment="prod",
)
```

```ts
import { integrationMetadata } from "gavio/integrations"

const metadata = integrationMetadata("openlit", {
  tenant: "acme",
  feature: "support-chat",
  environment: "prod",
})
```

```java
import io.gavio.integrations.IntegrationCatalog;

var metadata = IntegrationCatalog.metadata(
    "langchain",
    Map.of("tenant", "acme", "feature", "support-chat", "environment", "prod"));
```

These scalar labels flow into runtime events and cost dimensions without
exporting raw prompt or response text.

The optional Java bridge is documented in the repository's
[`Spring AI integration guide`](https://github.com/manojmallick/gavio/blob/main/docs/integrations/spring-ai.md).
Its sample uses a local mock model and enables PII, audit, and EU residency so
the governed request can be run without provider credentials.

## LangChain and LangGraph runtime bridge

Since: `v4.2.0` planned

The v4.2 development line adds optional Python and JavaScript `GavioChatModel`
adapters. Framework model calls run through the configured Gavio Gateway, so
registered interceptors, residency checks, provider routing, and runtime event
exporters remain active. LangGraph model nodes reuse the same adapter.

The first bridge supports text messages and normalized tool calls. Multimodal
content blocks are explicitly unsupported, and Gavio's post-interceptor safety
contract means responses are buffered before returning to the framework.
Python's framework dependencies are optional extras. JavaScript uses an
optional `@langchain/core` peer dependency.

| Framework | Python | JavaScript |
|---|---|---|
| LangChain core | `langchain-core` 1.x | `@langchain/core` 1.x |
| LangGraph | `langgraph` 1.x | `@langchain/langgraph` 1.x |

CI tests the supported minimums and the current 1.x versions. See the
[framework compatibility section](./integrations.md#langchain-and-langgraph-runtime-bridge).

## Ecosystem trust package

Since: `2.7.0`

The Ecosystem Trust Package adds a shared conformance vector and generated
compatibility matrix for the integration catalog. The matrix is generated from
the catalog vector, adapter payload vector, and ecosystem trust vector, then
checked by the SDK tests:

```bash
node scripts/gen-ecosystem-trust-matrix.mjs --check
```

The generated artifact is
`docs/integrations/compatibility-matrix.json`. It records the
`conformance-tested` trust level, metadata-only privacy boundary,
adapter-payload coverage, and the offline sample production app that exercises
each integration. Framework dependency versions and stability notes are listed
in the [framework compatibility matrix](
https://github.com/manojmallick/gavio/blob/main/docs/integrations/framework-compatibility.md).

## Adapter payloads

Since: `2.5.0`

Adapter payload helpers build metadata-only fragments for ecosystem SDK calls,
configs, callbacks, or telemetry wrappers. They do not import external SDKs.

| Tool | Payload target |
|---|---|
| LiteLLM | completion kwargs metadata and trace headers |
| promptfoo | default test metadata, Gavio vars, runtime assertions |
| Langfuse | trace and generation metadata |
| OpenLIT | OTel/OpenLIT span attributes |
| LangChain | `RunnableConfig` metadata and tags |
| LangGraph | `RunnableConfig` metadata, tags, and configurable ids |
| Vercel AI SDK | request headers and experimental telemetry metadata |

All adapter payloads share this envelope:

```json
{
  "schemaVersion": "gavio.integration-adapter.v1",
  "adapter": "langfuse",
  "target": "langfuse",
  "kind": "observability",
  "payload": {}
}
```

Content-bearing metadata fields such as `messages`, `content`, `diff`,
`prompt`, `response`, `output`, `renderedPrompt`, and `rendered_prompt` are
replaced with SHA-256 hash fields. Runtime-event source content is not copied
into the adapter summary.

```python
from gavio import integration_adapter_payload

payload = integration_adapter_payload(
    "langfuse",
    {"traceId": "trace_123", "data": {"status": "ok", "provider": "openai"}},
    metadata={"tenant": "acme", "prompt": "raw text"},
)
```

```ts
import { integrationAdapterPayload } from "gavio/integrations"

const payload = integrationAdapterPayload(
  "vercel-ai-sdk",
  { traceId: "trace_123", data: { status: "ok", provider: "openai" } },
  { metadata: { tenant: "acme", prompt: "raw text" } },
)
```

```java
import io.gavio.integrations.IntegrationAdapters;

var payload = IntegrationAdapters.payload(
    "langchain",
    Map.of("traceId", "trace_123", "data", Map.of("status", "ok", "provider", "openai")),
    Map.of("tenant", "acme", "prompt", "raw text"));
```
