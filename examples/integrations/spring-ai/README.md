# Spring AI governance example

This Spring Boot console app wraps an explicitly named Spring AI `ChatModel`
with Gavio. It uses a local mock model, so it makes no provider request and
needs no API key. The prompt contains an email address to demonstrate PII
redaction before the model call, with audit evidence and EU residency enabled.

From the repository root, run:

```bash
bash scripts/run-spring-ai-example.sh
```

The output shows whether the email reached the mock model, the Gavio trace and
model metadata, token usage, interceptors, detected PII types, and the residency
decision. The sample intentionally prints no raw prompt or audit payload.

The wrapper buffers `stream(Prompt)` until Gavio post-interceptors have
completed, then emits one `ChatResponse`. Use `call(Prompt)` when the caller
requires the ordinary request/response path.
