# Provider capability matrix (v4.1 implementation and evidence)

**B2 baseline:** merge commit `355b8f9` (PR #184). **F-ADP-04:** merged in PR #186; issue #185 is closed. **F-ADP-06:** merged in [PR #188](https://github.com/manojmallick/gavio/pull/188); issue #187 is closed.
**F-ADP-07 and F-ROUTE-01/02:** [PR #197](https://github.com/manojmallick/gavio/pull/197) merged at [commit `e65e5f5`](https://github.com/manojmallick/gavio/commit/e65e5f5a0d49eeb959667bc32e619ad9728564bf), adding Python, JavaScript, and Java vLLM/TGI adapters with shared offline vectors, policy routing, bounded retry/fallback, and route-level circuits. All 15 hosted PR checks passed. CI and benchmark results are recorded in [run 52350586097](https://github.com/manojmallick/gavio/actions/runs/52350586097) and [run 52350586008](https://github.com/manojmallick/gavio/actions/runs/52350586008). Narrow live CPU smokes passed with vLLM v0.36.0 on ARM64 and TGI v3.3.7 on x86_64, each using Qwen2.5-0.5B-Instruct. The TGI run and uploaded artifact are recorded in [run 52350620177](https://github.com/manojmallick/gavio/actions/runs/52350620177). These results cover only the tested engine/model/platform pairs and establish neither provider billing nor processing geography.

## Counting rule and current inventory

Count one maintained inference path for each separately maintained product/runtime integration with its own Gavio adapter contract across Python, JavaScript, and Java. Do not count model aliases, regions, a generic OpenAI-compatible URL, or the mock adapter as extra paths. OpenRouter counts separately: Gavio has a dedicated integration with OpenRouter authentication, model namespace, endpoint, and attribution headers, even though its completion payload shares the OpenAI wire format. Count vLLM and TGI together as one self-hosted compatibility path with separately reported engine evidence. Keep Discovery Engine separate because it is a search/grounding integration and estimates token usage rather than normalizing provider-reported token usage.

The merged B2 baseline has **six inference paths**, plus the Discovery Engine retrieval path. The roadmap's old `five current + three planned = eight` sentence omitted OpenRouter. Merged Bedrock is the seventh inference path, Mistral is the eighth, and PR #197 added the ninth self-hosted compatibility path. The nine-path implementation inventory is merged in `main`; v4.1 is not yet published, and its remaining release gates are open. Discovery Engine remains separate. Offline adapter tests do not certify live service compatibility, engine-version support, billing, or geography.

| Integration | Service maintainer | Classification | Python / JS / Java | Implementation / evidence | Counted inference path? | Evidence and limits |
|---|---|---|---:|---|---:|---|
| OpenAI Chat Completions | OpenAI | Dedicated hosted inference adapter | Yes / Yes / Yes | Offline B2 cases present | Yes | Shared tool-call vectors; B2 suite passes in all SDKs; no live evidence recorded |
| Anthropic Messages | Anthropic | Dedicated hosted inference adapter | Yes / Yes / Yes | Offline B2 cases present | Yes | Shared tool-call vectors; B2 suite passes in all SDKs; no live evidence recorded |
| Gemini `generateContent` | Google | Dedicated hosted inference adapter | Yes / Yes / Yes | Offline B2 cases present | Yes | Shared tool-call vectors and adapter tests; no live evidence recorded |
| Azure OpenAI deployments | Microsoft | Dedicated deployment adapter using the Chat Completions wire shape | Yes / Yes / Yes | Offline B2 cases present | Yes | Shared tool-call vectors; deployment and geography depend on operator configuration; no live evidence recorded |
| OpenRouter | OpenRouter | Dedicated hosted aggregation adapter using the Chat Completions wire shape | Yes / Yes / Yes | Offline B2 cases present | Yes | Dedicated URL/header/response tests; shared wire format does not make it a generic endpoint alias; no live evidence recorded |
| Ollama `/api/chat` | Ollama | Dedicated local inference runtime adapter | Yes / Yes / Yes | Offline B2 cases present | Yes | Shared tool-call vectors and local shape tests; no live Ollama-server run is evidenced |
| Google Discovery Engine / Vertex AI Search | Google Cloud | Specialized answer/search and grounding adapter | Yes / Yes / Yes | Tested offline | No; tracked separately | Shared three-SDK `discovery-engine.json` vectors; usage is estimated from text, cloud charges are not captured, and tool input is rejected explicitly |
| AWS Bedrock (`F-ADP-04`) | AWS | Dedicated Converse inference adapter | Yes / Yes / Yes | Merged PR #186; local F-ADP-04 fixture tests pass | Yes | Bearer API keys only; streaming, images, PDFs, IAM credential-chain and SigV4 are out of scope; no live evidence |
| Mistral La Plateforme (`F-ADP-06`) | Mistral AI | Dedicated native Chat Completions adapter | Yes / Yes / Yes | Merged in PR #188; shared vectors and scripted transports pass | Yes | Text streaming, function calls on complete, official EU/US endpoint declarations; no live evidence or bundled rate card |
| vLLM / TGI (`F-ADP-07`) | vLLM project / Hugging Face | One self-hosted compatibility path, with vLLM and TGI reported separately | Yes / Yes / Yes | Merged PR #197; hosted checks pass; scripted shared vectors and local tests; narrow live smokes for both engines | Yes, one path | vLLM smoke passed with `vllm/vllm-openai-cpu:v0.36.0-arm64` and Qwen2.5-0.5B-Instruct on ARM64. TGI v3.3.7 llama.cpp CPU smoke passed on x86_64 with model revision `7ae557604adf67be50417f59c2c2f167def9a775`. These do not establish broad model compatibility, billing, or geography |
| Cohere | Cohere | Enum-only value | Enum value only; no default adapter | Unsupported in this snapshot | No | No maintained adapter is registered in any SDK |
| Mock | Gavio | Development/test adapter | Yes / Yes / Yes | Tested offline | No | Useful for local runtime behavior only; not an external provider path |

The six-path B2 baseline, Bedrock, Mistral, and vLLM/TGI are implemented in each SDK, along with the separate Discovery Engine retrieval adapter. PR #197 merged the vLLM/TGI implementation into `main`. “Tested offline” means local mapper or adapter paths have fixture evidence. Exact vLLM and TGI image/model smokes are recorded in the release plan. They do not establish broad engine compatibility, service behavior beyond the tested calls, billing, or geography.

## Current adapter contract detail

F-SEC-11 adds opaque `PdfInput` request data, but no built-in provider adapter
maps PDFs to a provider wire format. A custom adapter must declare PDF support
and consume the sanitized bytes after the PII interceptor runs.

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
| vLLM / TGI | OpenAI-compatible `POST /v1/chat/completions`; default roots are `localhost:8000` and `localhost:8080` | Chat Completions `usage.prompt_tokens` / `completion_tokens`; absent usage is unknown. String-stream responses are estimated because the shared stream contract carries text only | Chat Completions function tools on `complete()`; tool-bearing streams reject before dispatch | No automatic inference from hostname. Only explicit operator-declared endpoint regions are used |
| Discovery Engine | `:answer` by default or `:search` mode | Estimated from prompt and result text; no provider-reported token usage is mapped | Tool declarations are rejected before dispatch | None; operator declaration only |

## Capability evidence and limitations

| Area | Observed in the merged source | B2 implication |
|---|---|---|
| Request form | The six B2 baseline adapters, Bedrock, Mistral, and the working-tree vLLM/TGI adapters implement non-streaming `complete()` calls. Mistral and self-hosted adapters also implement text streaming. OpenAI, Azure OpenAI, OpenRouter, Mistral, vLLM, and TGI reuse the Chat Completions mapper; provider-specific endpoint and region behavior remains separate. | Treat shared wire shape as reuse, not extra path count. Keep provider-specific endpoint, region, payload, and response vectors for each path. |
| Request and usage fields by path | OpenAI/Azure/OpenRouter/Mistral/vLLM/TGI use Chat Completions (`prompt_tokens`, `completion_tokens`); Anthropic Messages uses `input_tokens`, `output_tokens`; Gemini uses `usageMetadata.promptTokenCount` and `candidatesTokenCount`; Ollama `/api/chat` uses `prompt_eval_count` and `eval_count`; Bedrock Converse uses `usage.inputTokens` and `outputTokens`. Missing complete-response usage is marked unknown. Discovery Engine estimates prompt/answer tokens. | Keep provider-specific fields explicit in fixtures. Unknown usage yields an unknown structured cost assessment, while backward-compatible numeric token counters remain zero. Discovery Engine, Mistral, and self-hosted text-stream estimates must not be presented as provider-reported billing usage. |
| Model scope | Callers supply model IDs, while Azure uses a deployment name and Ollama uses a locally available model tag. OpenRouter uses provider/model IDs. No exhaustive, version-pinned model list is maintained here. | Record exact synthetic model identifiers in fixtures and describe rate/model coverage as partial unless a reviewed catalogue says otherwise. |
| Provider-native streaming | Bedrock Converse has a provider streaming API, but the Gavio Bedrock adapter does not implement it. Mistral and the working-tree self-hosted adapters read text deltas from SSE. The shared Gavio stream interface exposes strings only. | Mistral and self-hosted tool-bearing streams reject before dispatch. Final provider usage on these streams is not propagated, so Gavio labels stream usage `estimated-from-text`. Do not infer tool-stream support from provider API support. |
| Terminal and absent usage | Complete-response parsers read provider-specific fields and mark missing usage unknown. Discovery Engine estimates tokens from prompt and answer text. Mistral and self-hosted text streams can include final provider usage, but the current string-only contract does not expose it. | The missing-usage response case verifies an unknown structured cost assessment. Legacy numeric counters remain zero for compatibility and must not be interpreted alone as billed usage. |
| Tool calls | OpenAI, Azure OpenAI, OpenRouter, Mistral, vLLM, and TGI share Chat Completions `tools` / `tool_calls`; Anthropic maps `tool_use` / `tool_result`; Gemini maps function declarations/calls; Ollama maps tool calls with automatic choice only; Bedrock maps Converse `toolUse` / `toolResult`. Streaming tool-call deltas are unsupported. | Shared tool-call vectors and the Bedrock/Mistral/self-hosted adapter vectors are exercised offline in all three SDKs. Discovery Engine rejects tool declarations before dispatch. |
| Region declarations | Most adapters report no built-in endpoint regions. Bedrock resolves residency from the request model. Mistral declares only official EU and US endpoint hosts; global and arbitrary custom hosts report unknown. | Unknown/global Bedrock or Mistral routes fail closed for scoped calls. Mistral regional inference processes inference in the selected EU/EFTA or US region when the model and feature are available there. This does not establish regional location for account, API-key, billing, or usage-analytics data. A custom base URL does not prove where a proxy processes requests. These declarations are policy inputs, not external proof of processing geography. |
| Pricing | Adapters use Gavio's pricing assessment interface; model coverage depends on the configured or bundled rate card. Discovery Engine's token estimate does not capture its Google Cloud charges. | No row has complete verified rate-card coverage based on this repository snapshot. Unknown price must remain distinct from zero. Do not imply invoice reconciliation. |
| Errors, deadlines, cancellation | B2 tests cover 401/429/500. Bedrock tests cover 401/403/429/500, local timeout, cancellation, and AWS request-ID capture. Mistral tests cover local HTTP errors, request metadata, and cancellation before dispatch. Python can cancel the caller's wait while its `urllib` worker may continue until completion or timeout. | Cancellation before dispatch reports no provider call. After dispatch, cancellation carries an unknown spend assessment. Local tests do not prove a provider stopped processing after it received a request. |
| External evidence | vLLM and TGI each have one narrow live CPU smoke. No live Bedrock or Mistral call, provider-bill reconciliation, independent benchmark rerun, or outside compatibility result is recorded. | Keep both self-hosted smokes separate from hosted-provider billing, external validation, and processing-geography claims. Offline fixtures establish local serialization and behavior only. |

## Provider contract facts and limits

Provider facts below describe provider capabilities and the Gavio adapter's subset.

| Path | Published request, usage, tools, stream, and region facts | Scope consequence |
|---|---|---|
| Bedrock | AWS Converse supports messages, tool use, and streaming. Non-stream responses contain usage. Model and endpoint support vary by AWS Region and inference profile. Bearer API keys are supported for Converse. Prompt Management ARNs have request-field restrictions. | Gavio uses non-streaming Converse with an explicit Region and bearer key. AWS IAM credential-chain and SigV4 are not implemented. Prompt Management ARNs, streaming, and image input are not supported. Geo-profile prefixes are jurisdiction hints; global and unclassified profiles fail closed for scoped requests. |
| Mistral La Plateforme | Native chat completions use `https://api.mistral.ai/v1/chat/completions`; responses include usage and the API supports streaming and function calling. The global endpoint does not commit to a processing location. Regional inference offers EU/EFTA and US endpoints, with model and feature availability varying by region. Mistral documents a 1.1× list-price multiplier for regional inference. | The merged adapter uses the native endpoint, bearer authentication, function tools on `complete()`, and text-only SSE streaming. Global/custom endpoints remain unknown for residency. The final SSE usage event is not exposed by Gavio's current string stream API, and no Mistral rate card is bundled. Regional endpoint declarations do not make a residency claim for account/control-plane data. |
| vLLM | The server provides `/v1/chat/completions`, streaming, and tool calls; the model must have a chat template and tool behavior can depend on model support. | The working-tree adapter covers the OpenAI-compatible chat-completion shape, tools on `complete()`, and text-only streaming. A local smoke passed on `vllm/vllm-openai-cpu:v0.36.0-arm64` with Qwen2.5-0.5B-Instruct, with complete calls in all three SDKs and a JavaScript text-stream call. This is not a broad compatibility guarantee. Operator-declared endpoint region is the only region input Gavio can rely on. Compute cost remains unknown without operator pricing data. |
| TGI | Hugging Face documents an OpenAI-compatible `/v1/chat/completions` Messages API (from TGI 1.4.0), streaming, and tool support (from 1.4.3). The TGI project says it is in maintenance mode and recommends newer inference engines for future work. | The working-tree adapter covers the same OpenAI-compatible request shape, tools on `complete()`, and text-only streaming. One live smoke passed with a CPU llama.cpp build of TGI v3.3.7 from source commit `dfb3fbe78e0d1d69251bd33065591c61bafdfaa8`, model `Qwen/Qwen2.5-0.5B-Instruct` at revision `7ae557604adf67be50417f59c2c2f167def9a775`, and image ID `sha256:2c19b0d271eac369216bb6d7e5d7f010082e9d6a2058eb3a14c79b923b426534` on `linux/amd64`. Example 45 observed 29 prompt and 11 completion tokens, with cost unknown. Keep this exact pair separate from broad compatibility claims and label TGI's maintenance status clearly. |

Primary sources: [Bedrock Converse](https://docs.aws.amazon.com/bedrock/latest/userguide/conversation-inference.html), [Bedrock API keys](https://docs.aws.amazon.com/bedrock/latest/userguide/api-keys-use.html), [Bedrock endpoints](https://docs.aws.amazon.com/bedrock/latest/userguide/endpoints.html), [Bedrock inference-profile Regions](https://docs.aws.amazon.com/bedrock/latest/userguide/inference-profiles-support.html), [Mistral chat completions](https://docs.mistral.ai/inference/conversations/chat-completion), [Mistral regional inference](https://docs.mistral.ai/inference/regional-inference), [vLLM OpenAI-compatible server](https://docs.vllm.ai/en/latest/serving/openai_compatible_server/), [TGI API reference](https://huggingface.co/docs/text-generation-inference/en/reference/api_reference), and [TGI project status](https://huggingface.co/docs/text-generation-inference/en/index).

The offline evidence includes [`test-vectors/provider-adapters/v4.1-b2.json`](../test-vectors/provider-adapters/v4.1-b2.json), the Bedrock fixture [`test-vectors/provider-adapters/v4.1-fadp04-bedrock.json`](../test-vectors/provider-adapters/v4.1-fadp04-bedrock.json), the Mistral fixture [`test-vectors/provider-adapters/v4.1-fadp06-mistral.json`](../test-vectors/provider-adapters/v4.1-fadp06-mistral.json), and the working-tree self-hosted fixture [`test-vectors/provider-adapters/v4.1-fadp07-self-hosted.json`](../test-vectors/provider-adapters/v4.1-fadp07-self-hosted.json). The routing contract is in [`test-vectors/routing/v4.1-policy-routing.json`](../test-vectors/routing/v4.1-policy-routing.json). Python, JavaScript, and Java local tests exercise the self-hosted and routing vectors. The exact vLLM and TGI smokes are recorded above and in the release plan. No AWS or Mistral live request and no provider-bill reconciliation is recorded.

## Frozen offline case slots

The B2 inventory names 12 scenario groups per current inference path. The Bedrock fixture separately covers Converse success, tools, absent usage, unsupported streaming/content, direct and profile residency, HTTP statuses, timeout, cancellation, and required configuration. Mistral local tests cover native request and response mapping, tool calls, absent usage, finish reasons, streamed text, timeout, cancellation, final stream usage visibility limits, and endpoint declarations. The self-hosted fixture covers shared completion, tools, usage, text-stream behavior, HTTP errors, health, region declarations, and explicit unknown engine/live evidence. Unsupported capabilities must reject before dispatch. Local fixtures prove local behavior only.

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

The merged B2 fixture marks all 12 scenario groups implemented across six paths. Bedrock's separate vectors are merged and have local Python, JavaScript, and Java coverage. Mistral's merged fixture has local scripted-transport tests in all three SDKs. The merged PR #197 vLLM/TGI fixture and policy-routing vectors have local SDK coverage, and all hosted checks pass. Narrow live CPU smokes passed for vLLM v0.36.0 and TGI v3.3.7 with the exact pairs recorded above. Python's stdlib transport cannot guarantee the underlying request stops immediately after caller cancellation.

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
