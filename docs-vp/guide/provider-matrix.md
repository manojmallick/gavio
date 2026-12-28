# Provider capability matrix (v4.1 working evidence)

The six-path B2 baseline merged in PR #184 at `355b8f9`. Bedrock F-ADP-04 merged in [PR #186](https://github.com/manojmallick/gavio/pull/186), closing issue #185. Mistral F-ADP-06 is in progress under [issue #187](https://github.com/manojmallick/gavio/issues/187). This page tracks offline evidence only and does not certify live compatibility, billing, or processing geography.

## Count under review

The merged B2 baseline has six maintained inference paths—OpenAI, Anthropic, Gemini, Azure OpenAI, OpenRouter, and Ollama—plus the separate Discovery Engine search/grounding adapter. Merged Bedrock is the seventh inference path. The Mistral candidate would add the eighth. OpenRouter counts as its own path because Gavio maintains a dedicated integration with its own authentication, model namespace, endpoint, and attribution headers. Generic OpenAI-compatible URLs do not count as separate paths. vLLM and TGI are one planned self-hosted compatibility path.

The old path count omitted the existing OpenRouter integration. The v4.1 target remains nine inference paths after Mistral and one vLLM/TGI compatibility path are implemented. Discovery Engine remains separate. B2 review and Bedrock implementation are merged. The separate Bedrock and Mistral tests use local scripted HTTP and do not establish live service behavior. No Mistral request has been made.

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
| Mistral La Plateforme | Mistral AI | Candidate in all three | Offline F-ADP-06 fixture tests | Candidate path | Text streaming, function calls on complete, official EU/US declarations; no live evidence or bundled rate card |
| vLLM / TGI | vLLM project / Hugging Face | Not present | Blocked | Planned, one path | No adapter or conformance fixtures; keep engine variants in evidence |
| Cohere | Cohere | Enum only | Unsupported in this snapshot | No | No registered adapter |
| Mock | Gavio | Python, JS, Java | Tested offline | No | Local development/test behavior only |

“Tested offline” means at least some local mapper or adapter path has fixture evidence; it does not mean all 12 case slots pass.

## Important capability gaps and boundaries

- Gavio's Bedrock adapter does not implement streaming even though AWS Converse has a streaming API. The adapter rejects streaming before dispatch.
- The Mistral candidate reads streamed text deltas but rejects tool-bearing streams. Mistral can include token usage in the final SSE event, yet Gavio's shared string-only stream interface cannot expose it, so streamed usage is explicitly estimated from text.
- Caller-selected models are not covered by an exhaustive, version-pinned model catalogue. Azure uses an operator deployment name; Ollama uses a local model tag; OpenRouter uses a provider/model identifier.
- Current inference adapters distinguish missing provider usage through an `unknown` cost assessment. Backward-compatible numeric token counters still read as zero when provider usage is absent, so callers should use the structured assessment.
- Six inference adapters have normalized non-streaming tool translators. Ollama only accepts automatic tool choice. Streaming tool-call deltas are unsupported.
- Discovery Engine rejects requests containing tool declarations before dispatch so tool input cannot be silently lost.
- Bedrock resolves residency per request. Direct model IDs use the configured Region, geographic profile prefixes provide a jurisdiction hint, and global, unclassified, custom-endpoint, or mismatched-ARN routes remain unknown and fail closed for scoped calls. AWS notes that profile destinations can depend on the source Region and recommends checking `GetInferenceProfile` from every source Region for residency requirements. A custom base URL does not establish where a proxy processes requests. The region-aware wrapper preserves this model-dependent policy.
- Mistral declares only its official EU and US endpoint hosts. Its global endpoint and arbitrary custom base URLs remain region-unknown. Regional inference applies to supported inference models and features. Account, key, billing, and usage-analytics data do not inherit that inference location guarantee.
- Rate-card coverage is model-dependent; no complete provider catalogue or invoice reconciliation is established here. Discovery Engine's estimated token count does not capture Google Cloud charges.
- The Bedrock adapter accepts bearer API keys through `AWS_BEARER_TOKEN_BEDROCK`; AWS IAM credential-chain and SigV4 support are not included. No live provider evidence is recorded.
- Prompt Management ARNs are rejected before dispatch because their Converse request-field contract differs from this adapter's model-ID path.

AWS model and profile availability varies by Region. The Gavio adapter uses non-streaming Converse and maps request/response token counts and tool calls. See the [official-source detail in the canonical matrix](https://github.com/manojmallick/gavio/blob/main/docs/provider-matrix.md#provider-contract-facts-and-limits). The Bedrock adapter uses bearer API keys, and AWS IAM credential-chain and SigV4 support remain out of scope.

Mistral uses its native `/v1/chat/completions` endpoint with bearer authentication. Official EU and US regional inference hosts can declare inference jurisdiction when the model and feature are available there. Mistral documents a 1.1× list-price multiplier for regional inference. Gavio has no bundled Mistral rate card, and inference-region declarations do not establish account/control-plane data residency. See the [Mistral chat completion](https://docs.mistral.ai/inference/conversations/chat-completion) and [regional inference](https://docs.mistral.ai/inference/regional-inference) documentation.

## Twelve offline case slots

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

The B2 baseline implements all 12 named groups across six paths. The Bedrock fixture separately tests successful Converse mapping, tool round trip, absent usage, unsupported capability dispatch, direct and profile residency, authentication/configuration, error mapping, timeout, and cancellation. The Mistral fixture covers request/response mapping, tools, usage, finish reasons, streamed text, and endpoint declarations in all three SDKs. No AWS or Mistral request was sent.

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
