# Provider capability matrix (v4.1 implementation and evidence)

The six-path B2 baseline merged in PR #184 at `355b8f9`. Bedrock F-ADP-04 merged in [PR #186](https://github.com/manojmallick/gavio/pull/186), closing issue #185. Mistral F-ADP-06 merged in [PR #188](https://github.com/manojmallick/gavio/pull/188), closing issue #187. F-ADP-07 and F-ROUTE-01/02 merged in [PR #197](https://github.com/manojmallick/gavio/pull/197) at [commit `e65e5f5`](https://github.com/manojmallick/gavio/commit/e65e5f5a0d49eeb959667bc32e619ad9728564bf). All 15 hosted PR checks passed. Narrow live CPU smokes passed with vLLM v0.36.0 on ARM64 and TGI v3.3.7 on x86_64, each using Qwen2.5-0.5B-Instruct. The CI, benchmark, and TGI run/artifact evidence is recorded in [run 52350586097](https://github.com/manojmallick/gavio/actions/runs/52350586097), [run 52350586008](https://github.com/manojmallick/gavio/actions/runs/52350586008), and [run 52350620177](https://github.com/manojmallick/gavio/actions/runs/52350620177). These results cover only the tested engine/model/platform pairs and establish neither provider billing nor processing geography.

## Current inference-path count

The merged B2 baseline has six maintained inference paths—OpenAI, Anthropic, Gemini, Azure OpenAI, OpenRouter, and Ollama—plus the separate Discovery Engine search/grounding adapter. Merged Bedrock is the seventh inference path and merged Mistral is the eighth. OpenRouter counts as its own path because Gavio maintains a dedicated integration with its own authentication, model namespace, endpoint, and attribution headers. Generic OpenAI-compatible URLs do not count as separate paths. vLLM and TGI form one self-hosted compatibility path, with engine evidence reported separately.

The old path count omitted the existing OpenRouter integration. Merged PR #197 adds the ninth path. Discovery Engine remains separate. B2 review, Bedrock, and Mistral implementation are merged. v4.1.0 was released under the scoped owner exception, with external Bedrock/Mistral evidence still open. Their tests use local scripted HTTP and do not establish live service behavior. The exact vLLM and TGI smokes do not establish support beyond their tested image/model pairs. No Mistral or Bedrock live request or provider-bill reconciliation has been made.

| Integration | Maintainer | SDKs | Current status | Counted? | Key evidence or limitation |
|---|---|---|---|---:|---|
| OpenAI Chat Completions | OpenAI | Python, JS, Java | Tested offline | Yes | Shared tool-call translator vectors; lifecycle coverage varies by SDK; no live evidence recorded |
| Anthropic Messages | Anthropic | Python, JS, Java | Tested offline | Yes | Shared tool-call translator vectors; lifecycle coverage varies by SDK; no live evidence recorded |
| Gemini `generateContent` | Google | Python, JS, Java | Tested offline | Yes | Shared tool-call vectors and adapter tests; no live evidence recorded |
| Azure OpenAI deployments | Microsoft | Python, JS, Java | Tested offline | Yes | Chat Completions mapping; endpoint and geography are operator-configured |
| OpenRouter | OpenRouter | Python, JS, Java | Tested offline | Yes | Dedicated adapter and attribution headers; reuses OpenAI wire shape |
| Ollama `/api/chat` | Ollama | Python, JS, Java | Tested offline | Yes | Local shape tests; no live Ollama-server run is evidenced |
| Discovery Engine / Vertex AI Search | Google Cloud | Python, JS, Java | Tested offline | No; separate retrieval path | Shared three-SDK vectors; token use is estimated, not provider-reported |
| AWS Bedrock | AWS | Python, JS, Java | Merged PR #186; local F-ADP-04 tests | Yes | Bearer API keys only; local tests; no live evidence |
| Mistral La Plateforme | Mistral AI | Python, JS, Java | Merged PR #188; offline F-ADP-06 fixtures | Yes | Text streaming, function calls on complete, official EU/US declarations; no live evidence or bundled rate card |
| vLLM / TGI | vLLM project / Hugging Face | Python, JS, Java | Merged PR #197; hosted checks pass; scripted shared vectors and local tests; narrow live smokes for both engines | Yes, one path | vLLM smoke passed with image `vllm/vllm-openai-cpu:v0.36.0-arm64` and Qwen2.5-0.5B-Instruct on ARM64. TGI v3.3.7 llama.cpp CPU smoke passed with Qwen2.5-0.5B-Instruct revision `7ae557604adf67be50417f59c2c2f167def9a775` on x86_64. Neither result establishes broad model compatibility, billing, or geography |
| Cohere | Cohere | Enum only | Unsupported in this snapshot | No | No registered adapter |
| Mock | Gavio | Python, JS, Java | Tested offline | No | Local development/test behavior only |

“Tested offline” means at least some local mapper or adapter path has fixture evidence; it does not mean all 12 case slots pass.

## Important capability gaps and boundaries

- Gavio's Bedrock adapter does not implement streaming even though AWS Converse has a streaming API. The adapter rejects streaming before dispatch.
- The Mistral adapter reads streamed text deltas but rejects tool-bearing streams. Mistral can include token usage in the final SSE event, yet Gavio's shared string-only stream interface cannot expose it, so streamed usage is explicitly estimated from text.
- The working-tree vLLM/TGI adapters share the Chat Completions mapper for complete calls and text streams. Tool-bearing streams reject before dispatch, and stream usage is estimated because the string-only stream interface cannot expose final provider usage. Narrow CPU smokes passed on vLLM v0.36.0 ARM64 and TGI v3.3.7 x86_64 with Qwen2.5-0.5B-Instruct. Complete calls passed through all three SDKs against vLLM, and JavaScript text streaming passed. Neither engine result is a broad compatibility guarantee.
- Policy routing uses declared capabilities and endpoint regions plus optional caller-supplied cost estimates. Weighted selection is deterministic for the same seed and request key. Retries cover transient timeout, rate-limit, server, and unavailable errors. Authentication failures do not fall back. Cost estimates only constrain route choice and do not reserve or prove spend. Per-route circuit state is process-local.
- Caller-selected models are not covered by an exhaustive, version-pinned model catalogue. Azure uses an operator deployment name; Ollama uses a local model tag; OpenRouter uses a provider/model identifier.
- Current inference adapters distinguish missing provider usage through an `unknown` cost assessment. Backward-compatible numeric token counters still read as zero when provider usage is absent, so callers should use the structured assessment.
- The merged inference adapters have normalized non-streaming tool translators. Ollama only accepts automatic tool choice. Streaming tool-call deltas are unsupported.
- Discovery Engine rejects requests containing tool declarations before dispatch so tool input cannot be silently lost.
- Bedrock resolves residency per request. Direct model IDs use the configured Region, geographic profile prefixes provide a jurisdiction hint, and global, unclassified, custom-endpoint, or mismatched-ARN routes remain unknown and fail closed for scoped calls. AWS notes that profile destinations can depend on the source Region and recommends checking `GetInferenceProfile` from every source Region for residency requirements. A custom base URL does not establish where a proxy processes requests. The region-aware wrapper preserves this model-dependent policy.
- Mistral declares only its official EU and US endpoint hosts. Its global endpoint and arbitrary custom base URLs remain region-unknown. Regional inference applies to supported inference models and features. Account, key, billing, and usage-analytics data do not inherit that inference location guarantee.
- Rate-card coverage is model-dependent; no complete provider catalogue or invoice reconciliation is established here. Discovery Engine's estimated token count does not capture Google Cloud charges.
- The Bedrock adapter accepts bearer API keys through `AWS_BEARER_TOKEN_BEDROCK`; AWS IAM credential-chain and SigV4 support are not included. No live provider evidence is recorded.
- Prompt Management ARNs are rejected before dispatch because their Converse request-field contract differs from this adapter's model-ID path.

AWS model and profile availability varies by Region. The Gavio adapter uses non-streaming Converse and maps request/response token counts and tool calls. See the [official-source detail in the canonical matrix](https://github.com/manojmallick/gavio/blob/main/docs/provider-matrix.md#provider-contract-facts-and-limits). The Bedrock adapter uses bearer API keys, and AWS IAM credential-chain and SigV4 support remain out of scope.

Mistral uses its native `/v1/chat/completions` endpoint with bearer authentication. Official EU and US regional inference hosts can declare inference jurisdiction when the model and feature are available there. Mistral documents a 1.1× list-price multiplier for regional inference. Gavio has no bundled Mistral rate card, and inference-region declarations do not establish account/control-plane data residency. See the [Mistral chat completion](https://docs.mistral.ai/inference/conversations/chat-completion) and [regional inference](https://docs.mistral.ai/inference/regional-inference) documentation.

## Twelve offline case slots

The self-hosted fixture is [`v4.1-fadp07-self-hosted.json`](https://github.com/manojmallick/gavio/blob/main/test-vectors/provider-adapters/v4.1-fadp07-self-hosted.json). The routing selection vectors are [`v4.1-policy-routing.json`](https://github.com/manojmallick/gavio/blob/main/test-vectors/routing/v4.1-policy-routing.json). Both have local Python, JavaScript, and Java test coverage, and PR #197 hosted checks pass.

For every accepted inference path, use local scripted transports and fabricated data across all three SDKs:

1. `complete.success` — normalize a successful request and response.
2. `stream.delta` — assemble ordered deltas or reject before dispatch.
3. `stream.terminal-usage` — retain terminal usage or mark it unknown.
4. `usage.absent` — distinguish missing usage from billed zero.
5. `tools.roundtrip` — normalize supported tool calls and results.
6. `capability.unsupported` — reject unsupported input without dispatch.
7. `pricing.metadata` — preserve rate provenance and unknown state.
8. `region.missing` — deny a strict request before dispatch.
9. `region.disallowed` — deny conflicting regions with no fallback.
10. `error.mapping` — map authentication, rate-limit, and server failures.
11. `request.timeout` — enforce a local deadline and count dispatches.
12. `request.cancel` — represent cancellation without erasing uncertain spend.

The B2 baseline implements all 12 named groups across six paths. The Bedrock fixture separately tests successful Converse mapping, tool round trip, absent usage, unsupported capability dispatch, direct and profile residency, authentication/configuration, error mapping, timeout, and cancellation. Mistral local tests cover request/response mapping, tools, usage, finish reasons, streamed text, timeout, cancellation, and endpoint declarations in all three SDKs. The vLLM/TGI candidate and routing vectors have local coverage, with narrow live smokes for both engines noted above. No AWS or Mistral live request and no provider-bill reconciliation is recorded.

## Cancellation behavior

Python and JavaScript callers pass a cancellation signal in the request, while Java callers attach a `CancellationToken` to `GavioRequest`. Cancelling before HTTP dispatch reports `providerDispatched=false` and a `not-applicable` cost assessment. Cancelling after dispatch reports `providerDispatched=true` and an `unknown` cost assessment. JavaScript `fetch` and Java `HttpClient` receive a best-effort abort. Python's stdlib `urllib` worker may continue until the request completes or reaches its timeout.

```python
token = CancellationToken()
call = asyncio.create_task(gateway.complete(messages, cancellation_token=token))
token.cancel()
try:
    await call
except ProviderCancelledError as error:
    print(error.provider_dispatched, error.cost_assessment)
```

Local cancellation tests do not prove a provider stopped processing after it received a request.

See the [canonical provider matrix](https://github.com/manojmallick/gavio/blob/main/docs/provider-matrix.md), [roadmap](./roadmap.md), and [v4.0.1/v4.1 status](./v4.0.1-v4.1-status.md).
