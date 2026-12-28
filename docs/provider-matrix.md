# Provider capability matrix (v4.1 working evidence)

**B2 baseline:** merge commit `355b8f9` (PR #184). **F-ADP-04:** merged in PR #186; issue #185 is closed. **F-ADP-06:** implementation candidate tracked in issue #187.
**Status:** the six-path B2 offline baseline and AWS Bedrock are merged. The Mistral candidate adds an offline-tested native chat adapter in Python, JavaScript, and Java. Local scripted HTTP does not certify live compatibility, billing, or processing geography. No Mistral request has been made.

## Counting rule and current inventory

Count one maintained inference path for each separately maintained product/runtime integration with its own Gavio adapter contract across Python, JavaScript, and Java. Do not count model aliases, regions, a generic OpenAI-compatible URL, or the mock adapter as extra paths. OpenRouter counts separately: Gavio has a dedicated integration with OpenRouter authentication, model namespace, endpoint, and attribution headers, even though its completion payload shares the OpenAI wire format. Count vLLM and TGI together as one planned self-hosted compatibility path. Keep Discovery Engine separate because it is a search/grounding integration and estimates token usage rather than normalizing provider-reported token usage.

The merged B2 baseline has **six inference paths**, plus the Discovery Engine retrieval path. The roadmap's old `five current + three planned = eight` sentence omitted OpenRouter. Merged Bedrock is the seventh inference path. The Mistral candidate would add the eighth, and one vLLM/TGI compatibility path would complete the **nine-path v4.1 target**. Discovery Engine remains separate. Offline adapter tests do not certify live service compatibility or billing.

| Integration | Service maintainer | Classification | Python / JS / Java | Implementation / evidence | Counted inference path? | Evidence and limits |
|---|---|---|---:|---|---:|---|
| OpenAI Chat Completions | OpenAI | Dedicated hosted inference adapter | Yes / Yes / Yes | Offline B2 cases present | Yes | Shared tool-call vectors; B2 suite passes in all SDKs; no live evidence recorded |
| Anthropic Messages | Anthropic | Dedicated hosted inference adapter | Yes / Yes / Yes | Offline B2 cases present | Yes | Shared tool-call vectors; B2 suite passes in all SDKs; no live evidence recorded |
| Gemini `generateContent` | Google | Dedicated hosted inference adapter | Yes / Yes / Yes | Offline B2 cases present | Yes | Shared tool-call vectors and adapter tests; no live evidence recorded |
| Azure OpenAI deployments | Microsoft | Dedicated deployment adapter using the Chat Completions wire shape | Yes / Yes / Yes | Offline B2 cases present | Yes | Shared tool-call vectors; deployment and geography depend on operator configuration; no live evidence recorded |
| OpenRouter | OpenRouter | Dedicated hosted aggregation adapter using the Chat Completions wire shape | Yes / Yes / Yes | Offline B2 cases present | Yes | Dedicated URL/header/response tests; shared wire format does not make it a generic endpoint alias; no live evidence recorded |
| Ollama `/api/chat` | Ollama | Dedicated local inference runtime adapter | Yes / Yes / Yes | Offline B2 cases present | Yes | Shared tool-call vectors and local shape tests; no live Ollama-server run is evidenced |
| Google Discovery Engine / Vertex AI Search | Google Cloud | Specialized answer/search and grounding adapter | Yes / Yes / Yes | Tested offline | No; tracked separately | Shared three-SDK `discovery-engine.json` vectors; usage is estimated from text, cloud charges are not captured, and tool input is rejected explicitly |
| AWS Bedrock (`F-ADP-04`) | AWS | Dedicated Converse inference adapter | Yes / Yes / Yes | Merged PR #186; local F-ADP-04 fixture tests pass | Yes | Bearer API keys only; streaming, images, IAM credential-chain and SigV4 are out of scope; no live evidence |
| Mistral La Plateforme (`F-ADP-06`) | Mistral AI | Dedicated native Chat Completions adapter | Candidate / candidate / candidate | Local F-ADP-06 vectors and scripted transports pass in this branch | Candidate path | Text streaming, function calls on complete, official EU/US endpoint declarations; no live evidence or bundled rate card |
| vLLM / TGI (`F-ADP-07`) | vLLM project / Hugging Face | One planned self-hosted compatibility path | No enum or adapter | Blocked | Planned, one path | No engine-specific adapter or conformance fixtures in this snapshot; engine variants must be identified separately in evidence |
| Cohere | Cohere | Enum-only value | Enum value only; no default adapter | Unsupported in this snapshot | No | No maintained adapter is registered in any SDK |
| Mock | Gavio | Development/test adapter | Yes / Yes / Yes | Tested offline | No | Useful for local runtime behavior only; not an external provider path |

The six-path B2 baseline and Bedrock, plus the Discovery Engine retrieval adapter, are implemented in each SDK. Mistral is in the F-ADP-06 candidate branch and vLLM/TGI remains planned. “Tested offline” means local mapper or adapter paths have fixture evidence. B2, Bedrock, and Mistral local fixtures do not establish live service behavior.

## Current adapter contract detail

| Path | Request form in Gavio | Terminal usage mapping | Tool behavior | Built-in endpoint region |
|---|---|---|---|---|
| OpenAI | Chat Completions at the configured API base | `usage.prompt_tokens` / `completion_tokens`; missing usage is marked unknown in structured assessment | `tools`, `tool_choice`, assistant `tool_calls`, tool-role results | None; operator must wrap the adapter to declare a region |
| Azure OpenAI | `/openai/deployments/{deployment}/chat/completions?api-version=...`; deployment selects model | Same Chat Completions counters; absent usage is unknown | Same Chat Completions tool format | None; endpoint does not imply a verified jurisdiction |
| OpenRouter | `/api/v1/chat/completions` by default; `provider/model` model ID | Same Chat Completions counters; absent usage is unknown | Same Chat Completions tool format, plus optional attribution headers | None; custom base URLs remain caller configured |
| Anthropic | Messages API at `/v1/messages` | `usage.input_tokens` / `output_tokens`, with cache-read/write breakdown when supplied; absent usage is unknown | `tool_use` and `tool_result` blocks | None; operator declaration only |
| Gemini | `models/{model}:generateContent` | `usageMetadata.promptTokenCount` / `candidatesTokenCount`, with cached-content breakdown when supplied; absent usage is unknown | Function declarations and calls | None; operator declaration only |
| Ollama | `/api/chat`; Gavio sends `stream: false` | `prompt_eval_count` / `eval_count`; absent usage is unknown | Tool calls are mapped; only automatic tool choice is accepted | None; local host is operator configured |
| AWS Bedrock | `POST /model/{modelId}/converse` at the configured Region runtime endpoint | `usage.inputTokens` / `outputTokens`; absent usage is unknown | Converse `toolUse` / `toolResult`; named, auto and required choice | Request-aware direct Region or geo-profile jurisdiction; global, unclassified, custom-endpoint, and mismatched-ARN routes are unknown |
| Mistral La Plateforme | Native `POST /v1/chat/completions`; global by default, or official EU/US host | `usage.prompt_tokens` / `completion_tokens`; missing usage is unknown. String-stream responses are marked estimated because the shared stream contract carries text only | Chat Completions function tools and tool results on `complete()`; tool-bearing `stream()` requests reject before dispatch | Official EU/US hosts declare `mistral:eu` / `mistral:us`; global and arbitrary custom URLs are unknown |
| Discovery Engine | `:answer` by default or `:search` mode | Estimated from prompt and result text; no provider-reported token usage is mapped | Tool declarations are rejected before dispatch | None; operator declaration only |

## Capability evidence and limitations

| Area | Observed in the merged source | B2 implication |
|---|---|---|
| Request form | The six B2 baseline adapters and merged Bedrock implement non-streaming `complete()` calls. The Mistral candidate implements `complete()` and text streaming. OpenAI, Azure OpenAI, OpenRouter, and Mistral reuse the Chat Completions mapper; provider-specific endpoint and region behavior remains separate. | Treat shared wire shape as reuse, not extra path count. Keep provider-specific endpoint, region, payload, and response vectors for each path. |
| Request and usage fields by path | OpenAI/Azure/OpenRouter/Mistral use Chat Completions (`prompt_tokens`, `completion_tokens`); Anthropic Messages uses `input_tokens`, `output_tokens`; Gemini uses `usageMetadata.promptTokenCount` and `candidatesTokenCount`; Ollama `/api/chat` uses `prompt_eval_count` and `eval_count`; Bedrock Converse uses `usage.inputTokens` and `outputTokens`. Missing complete-response usage is marked unknown. Discovery Engine estimates prompt/answer tokens. | Keep provider-specific fields explicit in fixtures. Unknown usage yields an unknown structured cost assessment, while backward-compatible numeric token counters remain zero. Discovery Engine and Mistral text-stream estimates must not be presented as provider-reported billing usage. |
| Model scope | Callers supply model IDs, while Azure uses a deployment name and Ollama uses a locally available model tag. OpenRouter uses provider/model IDs. No exhaustive, version-pinned model list is maintained here. | Record exact synthetic model identifiers in fixtures and describe rate/model coverage as partial unless a reviewed catalogue says otherwise. |
| Provider-native streaming | Bedrock Converse has a provider streaming API, but the Gavio Bedrock adapter does not implement it. The Mistral candidate reads text deltas from SSE. The shared Gavio stream interface exposes strings only. | Mistral tool-bearing streams reject before dispatch. The final Mistral usage event is not propagated, so Gavio labels stream usage `estimated-from-text`. Do not infer tool-stream support from provider API support. |
| Terminal and absent usage | Complete-response parsers read provider-specific fields and mark missing usage unknown. Discovery Engine estimates tokens from prompt and answer text. Mistral text streams can include final provider usage, but the current string-only contract does not expose it. | The missing-usage response case verifies an unknown structured cost assessment. Legacy numeric counters remain zero for compatibility and must not be interpreted alone as billed usage. |
| Tool calls | OpenAI, Azure OpenAI, OpenRouter, and Mistral share Chat Completions `tools` / `tool_calls`; Anthropic maps `tool_use` / `tool_result`; Gemini maps function declarations/calls; Ollama maps tool calls with automatic choice only; Bedrock maps Converse `toolUse` / `toolResult`. Streaming tool-call deltas are unsupported. | Shared tool-call vectors and the Bedrock/Mistral adapter vectors are exercised offline in all three SDKs. Discovery Engine rejects tool declarations before dispatch. |
| Region declarations | Most adapters report no built-in endpoint regions. Bedrock resolves residency from the request model. Mistral declares only official EU and US endpoint hosts; global and arbitrary custom hosts report unknown. | Unknown/global Bedrock or Mistral routes fail closed for scoped calls. Mistral regional inference processes inference in the selected EU/EFTA or US region when the model and feature are available there. This does not establish regional location for account, API-key, billing, or usage-analytics data. A custom base URL does not prove where a proxy processes requests. These declarations are policy inputs, not external proof of processing geography. |
| Pricing | Adapters use Gavio's pricing assessment interface; model coverage depends on the configured or bundled rate card. Discovery Engine's token estimate does not capture its Google Cloud charges. | No row has complete verified rate-card coverage based on this repository snapshot. Unknown price must remain distinct from zero. Do not imply invoice reconciliation. |
| Errors, deadlines, cancellation | B2 tests cover 401/429/500. Bedrock tests cover 401/403/429/500, local timeout, cancellation, and AWS request-ID capture. Mistral tests cover local HTTP errors, request metadata, and cancellation before dispatch. Python can cancel the caller's wait while its `urllib` worker may continue until completion or timeout. | Cancellation before dispatch reports no provider call. After dispatch, cancellation carries an unknown spend assessment. Local tests do not prove a provider stopped processing after it received a request. |
| External evidence | No live provider run, independent benchmark, or outside compatibility result is recorded in this inventory. | Every live-evidence date remains “none recorded.” Offline fixtures establish local serialization and behavior only. |

## Provider contract facts and limits

Provider facts below describe provider capabilities and the Gavio adapter's subset.

| Path | Published request, usage, tools, stream, and region facts | Scope consequence |
|---|---|---|
| Bedrock | AWS Converse supports messages, tool use, and streaming. Non-stream responses contain usage. Model and endpoint support vary by AWS Region and inference profile. Bearer API keys are supported for Converse. Prompt Management ARNs have request-field restrictions. | Gavio uses non-streaming Converse with an explicit Region and bearer key. AWS IAM credential-chain and SigV4 are not implemented. Prompt Management ARNs, streaming, and image input are not supported. Geo-profile prefixes are jurisdiction hints; global and unclassified profiles fail closed for scoped requests. |
| Mistral La Plateforme | Native chat completions use `https://api.mistral.ai/v1/chat/completions`; responses include usage and the API supports streaming and function calling. The global endpoint does not commit to a processing location. Regional inference offers EU/EFTA and US endpoints, with model and feature availability varying by region. Mistral documents a 1.1× list-price multiplier for regional inference. | The candidate uses the native endpoint, bearer authentication, function tools on `complete()`, and text-only SSE streaming. Global/custom endpoints remain unknown for residency. The final SSE usage event is not exposed by Gavio's current string stream API, and no Mistral rate card is bundled. Regional endpoint declarations do not make a residency claim for account/control-plane data. |
| vLLM | The server provides `/v1/chat/completions`, streaming, and tool calls; the model must have a chat template and tool behavior can depend on model support. | Pin vLLM version, model, chat template, and tool parser in fixtures. Operator-declared endpoint region is the only region input Gavio can rely on. Compute cost is deployment-specific and needs an operator-supplied basis. |
| TGI | Hugging Face documents an OpenAI-compatible `/v1/chat/completions` Messages API (from TGI 1.4.0), streaming, and tool support (from 1.4.3). The TGI project says it is in maintenance mode and recommends newer inference engines for future work. | Keep TGI as a separately reported compatibility variant under the single F-ADP-07 path. Pin its supported version and label it best-effort compatibility; do not imply the same upstream maintenance outlook as vLLM. |

Primary sources: [Bedrock Converse](https://docs.aws.amazon.com/bedrock/latest/userguide/conversation-inference.html), [Bedrock API keys](https://docs.aws.amazon.com/bedrock/latest/userguide/api-keys-use.html), [Bedrock endpoints](https://docs.aws.amazon.com/bedrock/latest/userguide/endpoints.html), [Bedrock inference-profile Regions](https://docs.aws.amazon.com/bedrock/latest/userguide/inference-profiles-support.html), [Mistral chat completions](https://docs.mistral.ai/inference/conversations/chat-completion), [Mistral regional inference](https://docs.mistral.ai/inference/regional-inference), [vLLM OpenAI-compatible server](https://docs.vllm.ai/en/latest/serving/openai_compatible_server/), [TGI API reference](https://huggingface.co/docs/text-generation-inference/en/reference/api_reference), and [TGI project status](https://huggingface.co/docs/text-generation-inference/en/index).

The offline evidence includes [`test-vectors/provider-adapters/v4.1-b2.json`](../test-vectors/provider-adapters/v4.1-b2.json), the Bedrock fixture [`test-vectors/provider-adapters/v4.1-fadp04-bedrock.json`](../test-vectors/provider-adapters/v4.1-fadp04-bedrock.json), the Mistral fixture [`test-vectors/provider-adapters/v4.1-fadp06-mistral.json`](../test-vectors/provider-adapters/v4.1-fadp06-mistral.json), tool-calling vectors, and per-SDK adapter tests. No AWS or Mistral request or billable call was made.

## Frozen offline case slots

The B2 inventory names 12 scenario groups per current inference path. The Bedrock fixture separately covers Converse success, tools, absent usage, unsupported streaming/content, direct and profile residency, HTTP statuses, timeout, cancellation, and required configuration. The Mistral fixture covers native request and response mapping, tool calls, absent usage, finish reasons, streamed text, final stream usage visibility limits, and endpoint declarations. Unsupported capabilities must reject before dispatch. Local fixtures prove local behavior only.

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

The merged B2 fixture marks all 12 scenario groups implemented across six paths. Bedrock's separate vectors are merged and have local Python, JavaScript, and Java coverage. Mistral's candidate fixture has local scripted-transport tests in all three SDKs. The complete v4.1 release gate remains open for vLLM/TGI, routing/failover, external provider evidence, and broader release checks. Python's stdlib transport cannot guarantee the underlying request stops immediately after caller cancellation.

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
