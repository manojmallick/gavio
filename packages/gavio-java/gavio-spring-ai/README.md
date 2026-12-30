# Gavio Spring AI Integration

Optional Spring AI `ChatModel` decoration and Spring Boot auto-configuration
for Gavio. Requires Java 17+, Spring AI 2.1.x, and Spring Boot 4.2.x. The module
currently builds against Spring AI 2.1.1 and Spring Boot 4.2.1.

Add this module at the same release version as the other Gavio Java modules.
Set `gavio.spring-ai.delegate-bean-name` to the bean name of an existing Spring
AI provider model. The wrapper is available under `gavioSpringAiChatModel` and
does not replace or mark the provider model as primary.

```properties
gavio.spring-ai.delegate-bean-name=providerChatModel
gavio.spring-ai.provider-name=openai
gavio.spring-ai.model=gpt-4.1-mini
gavio.spring-ai.governance.pii-enabled=true
gavio.spring-ai.governance.audit-enabled=true
gavio.spring-ai.residency-jurisdiction=eu
gavio.spring-ai.endpoint-regions[0].id=eu-west-1
gavio.spring-ai.endpoint-regions[0].jurisdiction=eu
```

The module passes Spring AI chat options and tool callbacks to the named
delegate, while Gavio applies its request interceptors and adds a `gavio` map to
response metadata. The current gateway API is buffered, so `stream(Prompt)`
emits one complete response after post-interceptors finish. Non-text and
non-tool message parts fail before dispatch.

See the [integration guide](../../../docs/integrations/spring-ai.md) and the
[credential-free mock example](../../../examples/integrations/spring-ai/README.md).
