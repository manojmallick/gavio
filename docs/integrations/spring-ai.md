# Spring AI integration

Since: `4.2.0` (planned)

`gavio-spring-ai` is an optional Java module that decorates a Spring AI
`ChatModel` with Gavio governance. Spring AI retains ownership of prompts,
provider clients, tool callbacks, and application orchestration. Gavio wraps
the model call with configured runtime interceptors and returns trace, usage,
cost, latency, cache, and interceptor facts in Spring AI response metadata.

## Compatibility

The module is built for Java 17+, Spring AI 2.1.x, and Spring Boot 4.2.x. The
current source and example use Spring AI 2.1.1 with Spring Boot 4.2.1. The
adapter supports text and tool message parts. Other multimodal Spring AI parts
fail with an explicit unsupported-part error. The supported Java and Boot
baseline follows the [Spring AI project setup guide](https://docs.spring.io/spring-ai/reference/get-started/project-setup.html).
The module registers its configuration through the
[Spring Boot auto-configuration imports file](https://docs.spring.io/spring-boot/reference/features/developing-auto-configuration.html).

## Configure a named delegate

Add the `gavio-spring-ai` artifact at the same Gavio version as the other Java
modules, then select the underlying provider `ChatModel` by its Spring bean
name:

```properties
gavio.spring-ai.delegate-bean-name=openAiChatModel
gavio.spring-ai.provider-name=openai
gavio.spring-ai.model=gpt-4.1-mini
gavio.spring-ai.governance.pii-enabled=true
gavio.spring-ai.governance.audit-enabled=true
gavio.spring-ai.residency-jurisdiction=eu
gavio.spring-ai.endpoint-regions[0].id=eu-west-1
gavio.spring-ai.endpoint-regions[0].jurisdiction=eu
```

Auto-configuration stays inactive until `delegate-bean-name` is set. The Gavio
model is exposed as `gavioSpringAiChatModel` and is not marked primary, so the
underlying model remains available to Spring. The delegate must name the
provider model. Pointing it at the Gavio wrapper is rejected to prevent a
recursive call. Region declarations are operator-supplied policy inputs and do
not independently verify the provider's actual processing location.

## Request and response behavior

`GavioChatModel.call(Prompt)` routes the prompt through Gavio before invoking
the selected Spring AI model. Existing Spring AI tool callbacks and options are
passed through to that delegate. Gavio applies request governance and records
the model call. The wrapper does not execute Spring AI tools itself.

The returned `ChatResponse` preserves the generation and provider usage. Its
metadata includes a `gavio` map with `traceId`, `provider`, `model`, `costUsd`,
`latencyMs`, `cacheHit`, `interceptorsFired`, and `audited` fields.

The current Gavio gateway completion API is buffered. `stream(Prompt)` therefore
waits for the complete Gavio call and its post-interceptors, then emits one
`ChatResponse`. It does not produce incremental provider tokens. Unsupported
message parts fail before provider dispatch.

## Governance and audit

PII and audit auto-configuration are opt-in. When enabled, the default audit
sink is `StdoutSink`. Applications can provide an `AuditSink` bean or their own
Gavio `Interceptor` beans. PII is redacted before provider dispatch, audit
records contain metadata and hashes, and residency policy blocks a call when
declared endpoint regions do not satisfy the request.

## Run the sample

[`examples/integrations/spring-ai`](../../examples/integrations/spring-ai/README.md)
uses a local mock Spring AI model. It prints a trace ID, token counts,
interceptor metadata, PII detection, and the residency decision without
provider credentials or raw-prompt export:

```bash
bash scripts/run-spring-ai-example.sh
```

The example's mock provider is for an offline governance demonstration. It is
not a provider compatibility or performance benchmark.
