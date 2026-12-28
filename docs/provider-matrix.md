# Provider capability matrix (v4.1 B2 draft)

**Snapshot:** merged `main` at `dafe757`
**Status:** offline scenarios are implemented for the six current paths. Python, JavaScript, and Java each pass 84 B2 test instances. The full JavaScript suite passes 808 tests with 6 skipped, and its typecheck, build, and package smoke pass. Python cancellation stops the caller's wait but cannot guarantee the `urllib` worker socket stops before its timeout. No provider was contacted, so this is not live compatibility or billing certification.

## Counting rule and current inventory

Count one maintained inference path for each separately maintained product/runtime integration with its own Gavio adapter contract across Python, JavaScript, and Java. Do not count model aliases, regions, a generic OpenAI-compatible URL, or the mock adapter as extra paths. OpenRouter counts separately: Gavio has a dedicated integration with OpenRouter authentication, model namespace, endpoint, and attribution headers, even though its completion payload shares the OpenAI wire format. Count vLLM and TGI together as one planned self-hosted compatibility path. Keep Discovery Engine separate because it is a search/grounding integration and estimates token usage rather than normalizing provider-reported token usage.

This gives **six implemented inference paths**, plus the Discovery Engine retrieval path. The roadmap's `five current + three planned = eight` sentence omitted the maintained OpenRouter path. This revision uses **six current paths** as the B2 fixture baseline. The v4.1 release target becomes **nine inference paths** after Bedrock, Mistral, and one vLLM/TGI compatibility path are implemented. Discovery Engine remains separate. B2 does not certify the three planned adapters before they exist.

| Integration | Service maintainer | Classification | Python / JS / Java | B2 status | Counted inference path? | Evidence and limits |
|---|---|---|---:|---|---:|---|
| OpenAI Chat Completions | OpenAI | Dedicated hosted inference adapter | Yes / Yes / Yes | Offline B2 cases present | Yes | Shared tool-call vectors; B2 suite passes in all SDKs; no live evidence recorded |
| Anthropic Messages | Anthropic | Dedicated hosted inference adapter | Yes / Yes / Yes | Offline B2 cases present | Yes | Shared tool-call vectors; B2 suite passes in all SDKs; no live evidence recorded |
| Gemini `generateContent` | Google | Dedicated hosted inference adapter | Yes / Yes / Yes | Offline B2 cases present | Yes | Shared tool-call vectors and adapter tests; no live evidence recorded |
| Azure OpenAI deployments | Microsoft | Dedicated deployment adapter using the Chat Completions wire shape | Yes / Yes / Yes | Offline B2 cases present | Yes | Shared tool-call vectors; deployment and geography depend on operator configuration; no live evidence recorded |
| OpenRouter | OpenRouter | Dedicated hosted aggregation adapter using the Chat Completions wire shape | Yes / Yes / Yes | Offline B2 cases present | Yes | Dedicated URL/header/response tests; shared wire format does not make it a generic endpoint alias; no live evidence recorded |
| Ollama `/api/chat` | Ollama | Dedicated local inference runtime adapter | Yes / Yes / Yes | Offline B2 cases present | Yes | Shared tool-call vectors and local shape tests; no live Ollama-server run is evidenced |
| Google Discovery Engine / Vertex AI Search | Google Cloud | Specialized answer/search and grounding adapter | Yes / Yes / Yes | Tested offline | No; tracked separately | Shared three-SDK `discovery-engine.json` vectors; usage is estimated from text, cloud charges are not captured, and tool input is rejected explicitly |
| AWS Bedrock (`F-ADP-04`) | AWS | Planned dedicated adapter | Enum value only; no default adapter | Blocked | Planned | No adapter implementation or conformance fixtures in this snapshot |
| Mistral La Plateforme (`F-ADP-06`) | Mistral AI | Planned dedicated adapter | No enum or adapter | Blocked | Planned | No adapter implementation or conformance fixtures in this snapshot |
| vLLM / TGI (`F-ADP-07`) | vLLM project / Hugging Face | One planned self-hosted compatibility path | No enum or adapter | Blocked | Planned, one path | No engine-specific adapter or conformance fixtures in this snapshot; engine variants must be identified separately in evidence |
| Cohere | Cohere | Enum-only value | Enum value only; no default adapter | Unsupported in this snapshot | No | No maintained adapter is registered in any SDK |
| Mock | Gavio | Development/test adapter | Yes / Yes / Yes | Tested offline | No | Useful for local runtime behavior only; not an external provider path |

The seven non-mock adapters (six inference plus Discovery Engine) are present in each SDK's default registry. The provider enums also contain Bedrock and Cohere, but enum membership alone is not adapter coverage. Mistral and vLLM/TGI do not appear in the current enums or registries. “Tested offline” means local mapper or adapter paths have fixture evidence. B2 coverage passes in all three SDKs, while the local fixtures still do not establish live service behavior.

## Current adapter contract detail

| Path | Request form in Gavio | Terminal usage mapping | Tool behavior | Built-in endpoint region |
|---|---|---|---|---|
| OpenAI | Chat Completions at the configured API base | `usage.prompt_tokens` / `completion_tokens`; missing usage is marked unknown in structured assessment | `tools`, `tool_choice`, assistant `tool_calls`, tool-role results | None; operator must wrap the adapter to declare a region |
| Azure OpenAI | `/openai/deployments/{deployment}/chat/completions?api-version=...`; deployment selects model | Same Chat Completions counters; absent usage is unknown | Same Chat Completions tool format | None; endpoint does not imply a verified jurisdiction |
| OpenRouter | `/api/v1/chat/completions` by default; `provider/model` model ID | Same Chat Completions counters; absent usage is unknown | Same Chat Completions tool format, plus optional attribution headers | None; custom base URLs remain caller configured |
| Anthropic | Messages API at `/v1/messages` | `usage.input_tokens` / `output_tokens`, with cache-read/write breakdown when supplied; absent usage is unknown | `tool_use` and `tool_result` blocks | None; operator declaration only |
| Gemini | `models/{model}:generateContent` | `usageMetadata.promptTokenCount` / `candidatesTokenCount`, with cached-content breakdown when supplied; absent usage is unknown | Function declarations and calls | None; operator declaration only |
| Ollama | `/api/chat`; Gavio sends `stream: false` | `prompt_eval_count` / `eval_count`; absent usage is unknown | Tool calls are mapped; only automatic tool choice is accepted | None; local host is operator configured |
| Discovery Engine | `:answer` by default or `:search` mode | Estimated from prompt and result text; no provider-reported token usage is mapped | Tool declarations are rejected before dispatch | None; operator declaration only |

## Capability evidence and limitations

| Area | Observed in the merged source | B2 implication |
|---|---|---|
| Request form | The six inference adapters implement non-streaming `complete()` calls. OpenAI, Azure OpenAI, and OpenRouter share the Chat Completions translator; Anthropic, Gemini, and Ollama have provider-specific translators. | Treat shared wire shape as reuse, not extra path count. Keep provider-specific payload and response vectors for each path. |
| Request and usage fields by path | OpenAI/Azure/OpenRouter use Chat Completions (`prompt_tokens`, `completion_tokens`); Anthropic Messages uses `input_tokens`, `output_tokens`; Gemini uses `usageMetadata.promptTokenCount` and `candidatesTokenCount`; Ollama `/api/chat` uses `prompt_eval_count` and `eval_count`. Missing usage is now marked unknown in current inference adapters. Discovery Engine has no provider usage fields and estimates prompt/answer tokens. | Keep provider-specific fields explicit in fixtures. Unknown usage yields an unknown structured cost assessment, while backward-compatible numeric token counters remain zero. Discovery Engine estimates must not be presented as provider-reported billing usage. |
| Model scope | Callers supply model IDs, while Azure uses a deployment name and Ollama uses a locally available model tag. OpenRouter uses provider/model IDs. No exhaustive, version-pinned model list is maintained here. | Record exact synthetic model identifiers in fixtures and describe rate/model coverage as partial unless a reviewed catalogue says otherwise. |
| Provider-native streaming | None of the seven non-mock adapters overrides the base `stream()` method. The base method rejects streaming; the mock adapter is the only concrete stream implementation found. | Streaming is currently unsupported for all counted inference adapters. The v4.1 stream cases must verify explicit rejection until an adapter implements streaming; no streaming capability should be advertised from Gateway's API alone. |
| Terminal and absent usage | Complete-response parsers read provider-specific fields and mark missing usage unknown. Discovery Engine estimates tokens from prompt and answer text. Buffered streams mark usage estimated, but current non-mock provider adapters reject streaming before dispatch. | The missing-usage response case verifies an unknown structured cost assessment. Legacy numeric counters remain zero for compatibility and must not be interpreted alone as billed usage. |
| Tool calls | OpenAI, Azure OpenAI, and OpenRouter share Chat Completions `tools` / `tool_calls`; Anthropic maps to `tool_use` / `tool_result`; Gemini maps to function declarations/calls; Ollama maps tool calls but accepts only automatic tool choice. Streaming tool-call deltas are not implemented. Discovery Engine rejects requests containing tool declarations instead of silently omitting them. | Keep positive tool-call coverage only for the six inference paths and explicit rejection for Discovery Engine. Shared tool-calling vector runners exist in all three SDKs; current-worktree execution evidence is Python and Java. |
| Region declarations | Provider adapters report no built-in endpoint regions. The shared `RegionAwareAdapter` wrapper can carry operator-supplied endpoint declarations. | A declared region is an operator assertion used by Gavio policy; it is not proof of actual provider processing geography. The new Bedrock adapter needs an explicit no-fallback region contract. |
| Pricing | Adapters use Gavio's pricing assessment interface; model coverage depends on the configured or bundled rate card. Discovery Engine's token estimate does not capture its Google Cloud charges. | No row has complete verified rate-card coverage based on this repository snapshot. Unknown price must remain distinct from zero. Do not imply invoice reconciliation. |
| Errors, deadlines, cancellation | Current B2 runners cover 401/429/500 mapping, local timeout, and cancellation before and after dispatch. JavaScript `fetch` and Java `HttpClient` receive a best-effort abort. Python can cancel the caller's wait, but its `urllib` worker may continue until completion or timeout. | Cancellation before dispatch reports no provider call. After dispatch, cancellation carries an unknown spend assessment. Local tests do not prove a provider stopped processing after it received a request. |
| External evidence | No live provider run, independent benchmark, or outside compatibility result is recorded in this inventory. | Every live-evidence date remains “none recorded.” Offline fixtures establish local serialization and behavior only. |

## Official contract facts for planned adapters

These are provider-published contracts, not implemented Gavio capabilities. Model and API-version availability still need to be pinned in each shared fixture.

| Planned path | Published request, usage, tools, stream, and region facts | Scope consequence |
|---|---|---|
| Bedrock | AWS's `Converse` / `ConverseStream` API supports messages, tool use, and streaming. Non-stream responses contain a usage object; stream metadata carries usage at termination. Model and endpoint support vary by AWS Region and cross-Region inference profiles. | Use a region-specific `bedrock-runtime` endpoint and an explicit model/region allowlist. Do not treat endpoint availability as proof that a model is available there or silently use a cross-Region profile. Model-specific tool/stream restrictions need fixtures. |
| Mistral La Plateforme | Native chat completions use `https://api.mistral.ai/v1/chat/completions`; responses include usage and the API supports streaming and function calling. Mistral also publishes an OpenAI-compatible endpoint as public preview. Its EU and US regional endpoints have a surcharge, and model/feature availability varies by region. The global endpoint is not region-specific. | Prefer the native endpoint for the maintained adapter baseline; avoid relying on the preview route. Record exact region host, model, and supported function-call mode. Treat missing terminal stream usage as unknown until fixture evidence says otherwise. |
| vLLM | The server provides `/v1/chat/completions`, streaming, and tool calls; the model must have a chat template and tool behavior can depend on model support. | Pin vLLM version, model, chat template, and tool parser in fixtures. Operator-declared endpoint region is the only region input Gavio can rely on. Compute cost is deployment-specific and needs an operator-supplied basis. |
| TGI | Hugging Face documents an OpenAI-compatible `/v1/chat/completions` Messages API (from TGI 1.4.0), streaming, and tool support (from 1.4.3). The TGI project says it is in maintenance mode and recommends newer inference engines for future work. | Keep TGI as a separately reported compatibility variant under the single F-ADP-07 path. Pin its supported version and label it best-effort compatibility; do not imply the same upstream maintenance outlook as vLLM. |

Primary sources: [Bedrock Converse](https://docs.aws.amazon.com/bedrock/latest/userguide/conversation-inference.html), [Bedrock endpoints](https://docs.aws.amazon.com/bedrock/latest/userguide/endpoints.html), [Mistral chat completions](https://docs.mistral.ai/inference/conversations/chat-completion), [Mistral regional inference](https://docs.mistral.ai/inference/regional-inference), [vLLM OpenAI-compatible server](https://docs.vllm.ai/en/latest/serving/openai_compatible_server/), [TGI API reference](https://huggingface.co/docs/text-generation-inference/en/reference/api_reference), and [TGI project status](https://huggingface.co/docs/text-generation-inference/en/index).

The offline evidence primarily comes from [`test-vectors/tool-calling/`](../test-vectors/tool-calling/), the new B2 response fixture, and the per-SDK adapter tests. Discovery Engine has a separate shared vector at [`test-vectors/provider-adapters/discovery-engine.json`](../test-vectors/provider-adapters/discovery-engine.json). Cancellation vectors now cover before and after dispatch. The Python transport caveat and unrun JavaScript suite remain part of the evidence limits.

## Frozen offline case slots

The B2 inventory names 12 scenario groups per current inference path. Each SDK runner executes 84 provider-specific test instances across the six current paths, including separate stream, region, HTTP-status, and cancellation variants. Shared tool-calling vectors pass in all three SDKs. The JavaScript full suite passes 808 tests with 6 skipped, and typecheck, build, and package smoke pass. Unsupported capabilities must have an explicit expected rejection and zero provider dispatches. Local fixtures prove local behavior only.

| ID | Scenario | Required assertion |
|---|---|---|
| `complete.success` | Normal request and response | Native payload and normalized result match an independent expected fixture |
| `stream.delta` | Text deltas | Deltas are assembled in order, or the unsupported path rejects before dispatch |
| `stream.terminal-usage` | Final usage on stream termination | Terminal usage is preserved; if unavailable, usage is unknown rather than fabricated |
| `usage.absent` | Missing complete-response usage | Missing usage is distinguishable from a billed zero |
| `tools.roundtrip` | Tool declaration, call, and result | Supported tool format normalizes; unsupported behavior is explicit |
| `capability.unsupported` | A path receives an unsupported feature | Clear error and zero dispatches; no silent dropping |
| `pricing.metadata` | Known and unknown model rates | Rate-card provenance is retained; unknown is not reported as zero |
| `region.missing` | Strict region policy with no declaration | Request is denied before dispatch |
| `region.disallowed` | Declared endpoint conflicts with policy | Request is denied before dispatch; no default-region fallback |
| `error.mapping` | Authentication, rate limit, and server failures | Stable error class, status, and request identifier where supplied |
| `request.timeout` | Scripted request deadline | Deadline is enforced and dispatch count is accurate |
| `request.cancel` | Cancellation before and after dispatch | Cancellation is explicit and uncertain dispatched spend is not erased |

The shared fixture marks all 12 scenario groups as implemented. Python, JavaScript, and Java each pass 84 B2 test instances across the six current paths. The JavaScript full suite passes 808 tests with 6 skipped, and typecheck, build, and package smoke pass. The provider evidence gate remains open pending B2 review, external evidence, and implementation of planned adapters. Python's stdlib transport cannot guarantee the underlying request stops immediately after caller cancellation.

## Cancellation contract

Pass one cancellation signal per request. A cancellation observed before HTTP dispatch raises `ProviderCancelledError` / `ProviderCancelledException` with `providerDispatched=false` and a `not-applicable` cost assessment. After dispatch, cancellation raises the same typed error with `providerDispatched=true` and an `unknown` cost assessment. This avoids treating an uncertain provider acceptance as zero spend. JavaScript `fetch` and Java `HttpClient` receive a best-effort abort. Python cancels the caller's wait, but its stdlib `urllib` worker may continue until the request completes or reaches its timeout.

Python uses a `CancellationToken`:

```python
token = CancellationToken()
call = asyncio.create_task(gateway.complete(messages, cancellation_token=token))
token.cancel()
try:
    await call
except ProviderCancelledError as error:
    print(error.provider_dispatched, error.cost_assessment)
```

JavaScript accepts the platform `AbortSignal`:

```ts
const controller = new AbortController()
const call = gateway.complete({ messages, signal: controller.signal })
controller.abort()
```

Java requests accept a `CancellationToken`:

```java
CancellationToken token = new CancellationToken();
GavioRequest request = GavioRequest.builder()
    .provider(Provider.OPENAI)
    .model("gpt-4o-mini")
    .message("user", "Example")
    .cancellationToken(token)
    .build();
var call = gateway.complete(request);
token.cancel();
```

Cancellation tests use local scripted transports. They do not prove that a provider stopped processing after it received a request.

## Sources in this checkout

- Registry and enum: `packages/gavio-py/gavio/providers/__init__.py`, `packages/gavio-js/src/providers/index.ts`, `packages/gavio-java/gavio-core/src/main/java/io/gavio/GavioBuilder.java`, and each SDK's `Provider` type.
- Streaming base contract: each SDK's provider base/interface; concrete provider adapters currently implement `complete()`.
- Tool evidence: `packages/gavio-py/tests/unit/test_tool_calling.py`, `packages/gavio-js/tests/unit/tool-calling.test.ts`, and `packages/gavio-java/gavio-testing/src/test/java/io/gavio/vectors/ToolCallingVectorsTest.java`.
- Roadmap scope: [`roadmap.md`](./roadmap.md) and [`v4.0.1-v4.1-scope.md`](./v4.0.1-v4.1-scope.md).
