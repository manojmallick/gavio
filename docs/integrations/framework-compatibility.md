# Framework compatibility

This matrix describes the optional runtime bridges in the v4.2 development
line. CI examples use local or scripted providers. They verify adapter and
framework behavior without making live-provider, billing, or broad production
compatibility claims.

| Framework | Tested versions | Runtime baseline | Compatibility notes |
|---|---|---|---|
| LangChain core | Python `langchain-core` 1.0.0 minimum and current 1.9.8; JavaScript `@langchain/core` 1.3.0 minimum and current 1.5.7 | Python 3.10+; Node 18+ | Text prompts and normalized client-executed tools. Multimodal parts are rejected. |
| LangGraph | Python `langgraph` 1.0.0 minimum and current 1.3.6; JavaScript `@langchain/langgraph` 1.0.0 minimum and current 1.8.2 | Python 3.10+; Node 18+ | Uses the Gavio LangChain chat model for governed model nodes. |
| Spring AI | Spring AI 2.1.1 with Spring Boot 4.2.1 | Java 17+ | Text and tool message parts. The sample uses a local mock model. |
| Vercel AI SDK | `ai@7.1.22` | Node 22+ | Language-model middleware is experimental. Generate and stream calls route through Gavio. Stream output is buffered until Gavio post-interceptors finish. |
| LlamaIndex | `llama-index-core==0.14.26` | Python 3.11 and 3.12 | Uses the instrumentation API. The optional dependency range is 0.14.x, while CI currently pins 0.14.26. The handler observes events and does not mediate provider dispatch. |

The LangChain example lockfile pins its resolved JavaScript dependencies. The
Python CI exercises the documented minimum and current versions. Spring AI,
Vercel AI SDK, and LlamaIndex currently have one exact CI-tested version each.
The Vercel AI SDK entry should be rechecked whenever its experimental middleware
specification changes.

The v4.2 bridges preserve their documented text and tool support. Unsupported
framework message parts fail explicitly. Gavio's post-interceptor safety path
buffers streamed output, so the integrations do not claim token-time streaming.

Development installs for the Python bridges are available through optional
extras.

```bash
python -m pip install -e 'packages/gavio-py[langchain,langgraph,llamaindex]'
```

After v4.2.0 is published, install the matching Gavio package version and the
framework package used by the application. The JavaScript and Java bridges
remain optional so the base SDK stays framework-light.
