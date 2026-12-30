# Gavio — Java SDK

> AI request runtime and inspector for production systems. PII protection,
> audit trails, runtime events, reliability, cost intelligence, policy packs,
> production trust packages, platform runtime profiles, and provider adapters
> as composable interceptors.

`gavio` sits between your application and any LLM provider. The same request
passes through a pre/post interceptor chain — PII redaction, retries, caching,
budgets, audit logging, tool runtime, runtime events, runtime context — before and after the provider call. Same API in
[Python, Java, and JavaScript](https://github.com/manojmallick/gavio), enforced
by shared cross-SDK test vectors.

Part of the [Gavio](https://manojmallick.github.io/gavio) project. MIT licensed.

## Install

Multi-artifact Maven layout — depend only on what you need. `gavio-core` has
**zero mandatory runtime dependencies**.

```xml
<dependency>
  <groupId>io.github.manojmallick</groupId>
  <artifactId>gavio-core</artifactId>
  <version>4.1.0</version>
</dependency>
<dependency>
  <groupId>io.github.manojmallick</groupId>
  <artifactId>gavio-interceptor-pii</artifactId>
  <version>4.1.0</version>
</dependency>
<dependency>
  <groupId>io.github.manojmallick</groupId>
  <artifactId>gavio-interceptor-audit</artifactId>
  <version>4.1.0</version>
</dependency>
<dependency>
  <groupId>io.github.manojmallick</groupId>
  <artifactId>gavio-interceptor-reliability</artifactId>
  <version>4.1.0</version>
</dependency>
```

Requires Java 17+. See the [module map](#module-map) for all artifacts.

## Quick start (dev mode — no API key, no network)

`devMode(true)` wires a `MockProvider` plus, when `gavio-interceptor-audit` is on
the classpath, a stdout audit interceptor (auto-discovered via `ServiceLoader`).

```java
import io.gavio.Gateway;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.interceptors.audit.AuditRecord;
import io.gavio.interceptors.pii.PiiGuard;

Gateway gw = Gateway.builder()
    .devMode(true)              // MockProvider + stdout audit
    .use(new PiiGuard())        // redact PII before it leaves the process
    .build();

GavioResponse resp = gw.complete(
    GavioRequest.builder()
        .message("user", "Email jan@example.com about NL91ABNA0417164300")
        .agentId("demo")
        .build()
).join();

System.out.println(resp.content());                 // PII restored in the reply
System.out.printf("cost=$%.6f latency=%dms%n", resp.costUsd(), resp.latencyMs());
System.out.println("pii types: " + ((AuditRecord) resp.audit()).piiEntityTypes());
```

## Data residency

Declare every endpoint region an adapter may use. A scoped request fails closed when the adapter
has no region declaration or any declared endpoint does not match:

```java
import io.gavio.Gateway;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.providers.MockProvider;
import io.gavio.providers.RegionAwareAdapter;
import io.gavio.types.EndpointRegion;
import java.util.List;

var adapter = RegionAwareAdapter.withEndpointRegions(
    new MockProvider(), List.of(new EndpointRegion("eu-west-1", "eu")));
Gateway gateway = Gateway.builder().adapter(adapter).build();
GavioRequest request = GavioRequest.builder().message("user", "hello").residency("eu").build();
GavioResponse response = gateway.complete(request).join();
```

Use `.residency(List.of("eu-west-1"))` to pin the request to explicit endpoint identifiers. The
request selector and decision metadata are documented in the
[canonical spec](../../spec/README.md#data-residency-f-res-01); see [example 32](../../examples/java/32-data-residency/)
for a runnable allow-and-block flow.

All gateway calls return `CompletableFuture<GavioResponse>`; use `.join()`,
`.get()`, or compose with `thenApply(...)`.

## Tool Runtime

```java
import io.gavio.interceptors.toolruntime.ToolRuntimeInterceptor;

Gateway gw = Gateway.builder()
    .devMode(true)
    .use(ToolRuntimeInterceptor.builder().build())
    .build();
```

Tool Runtime reads `metadata("tools", ...)`, validates declared input/output
schemas, checks result freshness, detects configured conflicts, and records
provenance in `ctx.tools().get("runtime")`. Tool Runtime v2 also understands
`definitions`, `permissions`, `approvals`, `records`, and MCP metadata.

For MCP servers, add `mcp.server` to each tool definition and register
`McpGovernanceInterceptor` from `gavio-interceptor-pii` to allow-list servers
and redact PII/secrets in tool calls and results. See the
[MCP governance guide](../../docs/mcp-governance.md).

## Real providers

```java
import io.gavio.interceptors.audit.AuditInterceptor;
import io.gavio.interceptors.reliability.RetryInterceptor;
import io.gavio.interceptors.reliability.TimeoutPolicy;
import io.gavio.providers.anthropic.AnthropicAdapter;
import io.gavio.types.Sensitivity;

Gateway gw = Gateway.builder()
    .adapter(AnthropicAdapter.builder()
        .apiKey(System.getenv("ANTHROPIC_API_KEY"))
        .timeoutSeconds(30)
        .build())
    .model("claude-sonnet-4-6")
    .use(PiiGuard.builder().sensitivity(Sensitivity.STRICT).build())
    .use(AuditInterceptor.builder().build())          // stdout sink
    .use(TimeoutPolicy.builder().timeoutSeconds(30).build())
    .use(RetryInterceptor.builder().maxAttempts(3).build())
    .build();

GavioResponse resp = gw.complete(
    GavioRequest.builder().message("user", "Hi").build()).join();
```

`OpenAiAdapter`, `GeminiAdapter`, `AzureOpenAiAdapter`,
`DiscoveryEngineAdapter`, `OpenRouterAdapter`, `OllamaAdapter`, `BedrockAdapter`,
`MistralAdapter`, `VllmAdapter`, and `TgiAdapter` work the
same way — switching providers is a config change, never an application change.
Reliability policies implement `ExecutorPolicy`
and wrap the provider executor — the first registered is outermost.

The merged Mistral adapter reads `MISTRAL_API_KEY` by default and supports the
official `global`, `eu`, and `us` inference hosts. Only official EU/US hosts
declare inference jurisdiction. Global and arbitrary custom base URLs remain
unknown for residency. Complete calls support function tools and
provider-reported usage. Text streaming rejects tool-bearing requests and
reports estimated token usage because the shared stream API returns text only.

The v4.1.0 release adds the `gavio-provider-self-hosted` module
with `VllmAdapter` and `TgiAdapter`. They use OpenAI-compatible Chat
Completions, accept an optional bearer key and operator-declared endpoint
regions, and report unknown cost when no local rate card exists. Complete
calls support tools. Text streaming rejects tools and reports estimated usage.
A narrow live smoke passed with the vLLM v0.36.0 ARM64 CPU image and
Qwen2.5-0.5B-Instruct. A separate hosted smoke ran Python example 45 with TGI
v3.3.7 on x86_64 and the pinned Qwen2.5-0.5B-Instruct revision. These exact
pairs do not establish broad compatibility. See
[example 45](../../examples/java/45-self-hosted-vllm-tgi/) and the
[v4.1 release plan](../../docs/release-v4.1.md).

The `PolicyRouter` released in v4.1.0 selects routes using declared capability,
residency, optional estimated-cost, and weighted-selection rules. It retries
transient provider errors and records fallback attempts in Inspector. Cost
estimates are filters, not billing or budget reservations. See the
[routing contract](../../docs/interceptors.md#policy-routing-and-bounded-fallback-f-route-0102)
and [example 46](../../examples/java/46-policy-routing/).

This v4.2 development branch adds optional shared strict-budget reservations
through `PostgresStrictBudgetStore`. Pass a JDBC `DataSource` and add a
PostgreSQL driver to the application runtime. Apply the shared
[`V001` migration](../../schemas/postgres/V001__strict_budget_reservations.sql).
See the [PostgreSQL store guide](../../docs/postgres-strict-budget.md) and
[example 47](../../examples/java/47-postgres-strict-budget/).

Streaming buffers the provider stream (`F-REL-06`) so post-interceptors run on
the complete response — the publisher emits the fully processed content:

```java
Flow.Publisher<String> out = gw.stream(List.of(Message.of("user", "Hi")));
```

Embeddings run through the same pipeline — inputs are PII-scanned before the
provider's embedding API is called:

```java
GavioResponse resp = gw.embed(List.of("index this: contact jan@example.com")).join();
System.out.println(resp.embeddings().size());   // one vector per input, PII never left
```

## The Inspector

An embedded, zero-dependency visualizer for the pipeline: live traces,
per-interceptor waterfalls, PII redaction diffs, multi-agent call graphs,
replay, RED stats, and a read-only production dashboard.

```java
Gateway gw = Gateway.builder().devMode(true).inspect(true).build();
// open http://127.0.0.1:7411 and send a request
```

Capture modes: full (dev-mode default), redacted, and metadata (default
outside dev mode — no content, no replay). The `gavio inspect --store` CLI
for JSONL audit files is Python-only; the Java inspector serves the same
dashboard endpoints from its embedded server.

## Runtime export

```java
import io.gavio.exporters.JsonlRuntimeExporter;
import io.gavio.exporters.OtelSpanExporter;

Gateway gw = Gateway.builder()
    .devMode(true)
    .exporter(new JsonlRuntimeExporter(Path.of("runtime-events.jsonl")))
    .exporter(new OtelSpanExporter(Path.of("otel-spans.jsonl"), "checkout-api"))
    .build();
```

Runtime export (v1.1.0) writes metadata-safe JSONL events for integrations. The
exporter strips `messages`, `content`, and `diff` by default, even when the
local Inspector is in full capture mode. Observability + OTel (v1.3.0) maps
the same stream into OpenTelemetry-style span JSON (`F-OBS-07`).

## Self-hosted Control Plane

```java
Gateway gw = Gateway.builder()
    .devMode(true)
    .controlPlane("http://127.0.0.1:8787", runtimeKey, "project:prod-support")
    .build();
```

Control Plane support (v1.7.0) loads runtime config from an optional
self-hosted server, caches the last successful config, and can fail open or
closed during outages. v2.3.0 adds durable JSON file, SQLite, and Postgres
storage modes to the control-plane app. The same surface is available through
`io.gavio.controlplane.ControlPlaneClient`.

## Ecosystem integrations

```java
import io.gavio.integrations.IntegrationCatalog;
import io.gavio.integrations.IntegrationAdapters;

var metadata = IntegrationCatalog.metadata(
    "langchain",
    Map.of("tenant", "acme", "feature", "support-chat", "environment", "prod"));
var rows = IntegrationCatalog.compatibilityMatrix();
var adapter = IntegrationAdapters.payload(
    "langchain",
    Map.of("traceId", "trace_123", "data", Map.of("status", "ok", "provider", "openai")),
    Map.of("tenant", "acme", "feature", "support-chat", "prompt", "raw prompt text"));
```

Ecosystem integration helpers (v1.9.0, `F-INT-01`) provide dependency-light
metadata labels and compatibility rows for common gateways, observability
tools, eval tools, frameworks, and provider SDKs. Ecosystem adapter helpers
(v2.5.0, `F-INT-02`) add metadata-only payload fragments for LiteLLM,
promptfoo, Langfuse, OpenLIT, LangChain, LangGraph, and the Vercel AI SDK.

## Platform Runtime Profile

```java
import io.gavio.platform.PlatformRuntime;

Map<String, Object> profile = PlatformRuntime.builder("platform-prod-support")
    .generatedAt("2026-07-12T12:00:00Z")
    .runtime(Map.of("environment", "production", "eventExportMode", "metadata_only"))
    .surfaces(List.of(
        "runtime_events",
        "audit_hashes",
        "policy_packs",
        "cost_governance",
        "tool_runtime",
        "trust_evidence"))
    .build();
```

Platform Runtime Profile support (v2.0.0, `F-PLAT-01`) creates deterministic,
metadata-only readiness reports for production runtime posture.

## Production Trust Package

```java
import io.gavio.trust.ProductionTrust;
import io.gavio.trust.ProductionTrustVerification;

Map<String, Object> bundle = ProductionTrust.builder("trust-prod-support-2026-07-12")
    .generatedAt("2026-07-12T12:00:00Z")
    .release("4.1.0", "v4.1.0", commit)
    .runtime("production", "project:prod-support", true, "metadata_only")
    .auditChain(recordCount, chainOk, headHash, tailHash)
    .build();

ProductionTrustVerification result = ProductionTrust.verify(bundle);
```

Production Trust Package support (v1.8.0, `F-TRUST-01`) creates deterministic,
metadata-only release evidence bundles for audit-chain, runtime-event, policy,
benchmark, and document review. `ResidencyEvidenceReport` adds a UTC-bounded
residency summary after verifying the complete source chain; `bundleHash` is an
integrity hash, not a private-key signature. See
[`docs/trust-package.md`](../../docs/trust-package.md#residency-period-reports).

## Prompt Registry + Evals

```java
PromptRegistry registry = new PromptRegistry();
registry.register(new PromptTemplate(
    "support.reply",
    "2026-07-12",
    List.of(
        Message.of("system", "You are concise."),
        Message.of("user", "Reply to {{ customer }} about {{ topic }}.")),
    List.of("customer", "topic"),
    Map.of()));

EvalReport report = new EvalSuite("support-smoke", List.of(new EvalCase(
    "refund",
    "support.reply",
    null,
    Map.of("customer", "Avery", "topic", "refund"),
    List.of(new EvalAssertion("contains", "refund", false)),
    Map.of()))).run(registry, (prompt, testCase) -> "Avery refund approved");
```

Prompt Registry + Evals (v1.4.0) adds versioned prompt templates,
metadata-only lineage, deterministic pass/fail reports, and SHA-256 output
hashes instead of raw model output (`F-EVAL-01/02`).

Java v2.2.0 adds Prompt Registry v2 manifests with signed file loading,
semantic-version selectors, approval metadata, and metadata-safe diffs
(`F-EVAL-04`).

Java v2.4.0 adds prompt-to-eval links, per-version regression gates, failure
triage metadata, and prompt release bundles (`F-EVAL-05`).

## What's inside

Every feature is an interceptor you compose explicitly — no hidden magic.

- **Privacy & security** — `PiiGuard` with Email, IBAN (mod-97), BSN (11-proef),
  CreditCard (Luhn), Phone, IP, SSN scanners, redact/mask/tag/block + restore,
  and custom scanners via the `PiiScanner` SPI (`F-SEC-01`); `SecretScanner`
  (`F-SEC-04`); `PromptInjectionGuard` (`F-SEC-05`); embedding call guard
  (`F-SEC-10`); Policy Pack manifests for core, FinTech, custom regex-rule
  packs, and the signed domain catalog with load/override/signature APIs
  (`F-PACK-01/02/05`).
- **Reliability** — `RetryInterceptor` (`F-REL-01`), `FallbackChain`
  (`F-REL-02`), `CircuitBreaker` (`F-REL-03`), `LoadBalancer` (`F-REL-04`),
  buffered streaming (`F-REL-06`), `TimeoutPolicy` (`F-REL-07`).
- **Caching** — `SemanticCache`: SHA-256 exact + semantic (cosine) cache with
  in-memory and Redis backends (`F-CACHE-01/02/03/04`).
- **Cost & governance** — per-request cost tracking via `PricingProvider`
  (`F-GOV-01`), `CostControl` budget caps (`F-GOV-02`), `RateLimiter`
  (`F-GOV-03`), `ModelPolicy` (`F-GOV-04`), `CostRouter` (`F-GOV-06`), Cost
  Governance v2 budget policies, decisions, and reports (v1.2.0).
- **Observability** — `AuditInterceptor` with SHA-256 content hashes, never raw
  text (`F-OBS-01`), tamper-evident hash chain (`F-OBS-02`), multi-agent DAG
  tracing via `agentId`/`parentTraceId` (`F-OBS-03`), prompt lineage
  (`F-OBS-04`), `MetricsInterceptor` Prometheus metrics (`F-OBS-08`),
  `StdoutSink`.
- **Prompt Registry + Evals** — `PromptRegistry`, `PromptTemplate`, and
  `EvalSuite` in `io.gavio.prompts`, plus signed manifests, semantic-version
  selectors, approvals, metadata-safe prompt diffs, prompt-to-eval links,
  triage metadata, and prompt release bundles (`F-EVAL-01/02/04/05`).
- **Runtime export** — metadata-safe JSONL runtime events (`F-EXP-01`) and
  OpenTelemetry-style span JSON (`F-OBS-07`) for gateway, observability, and
  eval integrations.
- **Control Plane** — optional self-hosted runtime config with policy rollout,
  budget config, audit search, config snapshots, SDK cache fallback, durable
  SQLite/Postgres app storage, and `io.gavio.controlplane.ControlPlaneClient`
  (v1.7.0).
- **Production Trust Package** — metadata-only release evidence bundles with
  deterministic hashes, privacy checks, audit-chain evidence, runtime-event
  evidence, and document/control pointers (`F-TRUST-01`).
- **Quality** — `GuardrailsInterceptor` with `JsonSchemaValidator` and regex
  validators (`F-QUA-01/02`), composite `RiskScorer` (`F-QUA-06`).
- **Inspector** — dev-time visualizer (`F-DX-09/10`), agent call graphs and
  session views (`F-OBS-10`), trace replay (`F-DX-11`), PII-sanitized
  test-case export (`F-DX-12`), read-only production dashboard (`F-DX-08`).
- **Developer experience** — dev mode (`F-DX-01`), dry-run (`F-DX-02`),
  `GavioTestKit` + `MockProvider` + `GavioAssertions` in `gavio-testing`
  (`F-DX-03`), `GavioOpenAI` drop-in shim (`F-DX-04`).
- **Providers** — OpenAI, Anthropic, Gemini, Azure OpenAI, Discovery Engine /
  Vertex AI Search, OpenRouter, Ollama, AWS Bedrock Converse, Mistral La
  Plateforme, vLLM, TGI, Mock — all over `java.net.http.HttpClient`. The v4.1.0
  candidate adds Mistral, vLLM, and TGI.

See the [documentation site](https://manojmallick.github.io/gavio), the
[Java guide](../../docs/packages/java.md), the runnable
[examples](../../examples/), and the [CHANGELOG](../../CHANGELOG.md) for
version-by-version detail.

## Build & test

```bash
mvn test              # JUnit 5 suite, all modules
```

## Module map

All artifacts share the `io.github.manojmallick` group id and candidate version `4.1.0`.

| Artifact | Contains |
|---|---|
| `gavio-core` | Gateway, request/response model, interceptor chain, Tool Runtime, Production Trust Package, pricing, inspector, OpenAI shim, zero-dep JSON |
| `gavio-interceptor-pii` | PiiGuard, McpGovernanceInterceptor, PiiScanner SPI, built-in scanners, SecretScanner, PromptInjectionGuard |
| `gavio-interceptor-audit` | AuditInterceptor, AuditSink, AuditRecord, hash chain, StdoutSink |
| `gavio-interceptor-reliability` | RetryInterceptor, FallbackChain, CircuitBreaker, LoadBalancer, TimeoutPolicy |
| `gavio-interceptor-cache` | SemanticCache, memory/Redis backends, vector backends |
| `gavio-interceptor-governance` | CostControl, RateLimiter, ModelPolicy, CostRouter, BudgetPolicyControl, CostGovernanceReport |
| `gavio-interceptor-guardrails` | GuardrailsInterceptor, JsonSchemaValidator, regex validators |
| `gavio-interceptor-metrics` | MetricsInterceptor, PrometheusMetrics |
| `gavio-interceptor-quality` | RiskScorer |
| `gavio-provider-openai` / `-anthropic` / `-gemini` / `-discovery-engine` / `-azure` / `-openrouter` / `-ollama` / `-bedrock` / `-mistral` / `-self-hosted` | Provider adapters |
| `gavio-spring-ai` | Spring AI `ChatModel` governance bridge and Boot auto-configuration |
| `gavio-testing` | GavioTestKit, MockProvider, GavioAssertions, Fixtures |
