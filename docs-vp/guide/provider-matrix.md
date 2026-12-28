# Provider capability matrix (v4.1 B2 draft)

This is the draft source and offline-test inventory for the v4.1 provider work. It records local repository evidence only; it is not a live compatibility or billing certification.

## Count under review

The current three-SDK registries contain six maintained inference paths—OpenAI, Anthropic, Gemini, Azure OpenAI, OpenRouter, and Ollama—plus the separate Discovery Engine search/grounding adapter. OpenRouter counts as its own path because Gavio maintains a dedicated integration with its own authentication, model namespace, endpoint, and attribution headers. Generic OpenAI-compatible URLs do not count as separate paths. vLLM and TGI are one planned self-hosted compatibility path.

The roadmap's original `five current + Bedrock + Mistral + vLLM/TGI = eight` count omitted the existing OpenRouter integration. This revision uses six implemented inference paths for the B2 fixture baseline. The v4.1 release target becomes nine paths after Bedrock, Mistral, and one vLLM/TGI compatibility path are implemented. Discovery Engine remains a separate retrieval integration. Python, JavaScript, and Java each pass 84 B2 test instances. The full JavaScript suite passes 808 tests with 6 skipped, and its typecheck, build, and package smoke pass. Cancellation is implemented before and after dispatch. Python's `urllib` worker may continue until its timeout after the caller is cancelled. No v4.1 exit gate is marked passed.

| Integration | Maintainer | SDKs | Current status | Counted? | Key evidence or limitation |
|---|---|---|---|---:|---|
| OpenAI Chat Completions | OpenAI | Python, JS, Java | Tested offline | Yes | Shared tool-call translator vectors; lifecycle coverage varies by SDK; no live evidence recorded |
| Anthropic Messages | Anthropic | Python, JS, Java | Tested offline | Yes | Shared tool-call translator vectors; lifecycle coverage varies by SDK; no live evidence recorded |
| Gemini `generateContent` | Google | Python, JS, Java | Tested offline | Yes | Shared tool-call vectors and adapter tests; no live evidence recorded |
| Azure OpenAI deployments | Microsoft | Python, JS, Java | Tested offline | Yes | Chat Completions mapping; endpoint and geography are operator-configured |
| OpenRouter | OpenRouter | Python, JS, Java | Tested offline | Yes | Dedicated adapter and attribution headers; reuses OpenAI wire shape |
| Ollama `/api/chat` | Ollama | Python, JS, Java | Tested offline | Yes | Local shape tests; no live Ollama-server run is evidenced |
| Discovery Engine / Vertex AI Search | Google Cloud | Python, JS, Java | Tested offline | No; separate retrieval path | Shared three-SDK vectors; token use is estimated, not provider-reported |
| AWS Bedrock | AWS | Enum only | Blocked | Planned | No registered adapter or conformance fixtures |
| Mistral La Plateforme | Mistral AI | Not present | Blocked | Planned | No enum, adapter, or conformance fixtures |
| vLLM / TGI | vLLM project / Hugging Face | Not present | Blocked | Planned, one path | No adapter or conformance fixtures; keep engine variants in evidence |
| Cohere | Cohere | Enum only | Unsupported in this snapshot | No | No registered adapter |
| Mock | Gavio | Python, JS, Java | Tested offline | No | Local development/test behavior only |

“Tested offline” means at least some local mapper or adapter path has fixture evidence; it does not mean all 12 case slots pass.

## Important capability gaps

- None of the current non-mock adapters implements provider-native streaming. The adapter base contract rejects it; the mock stream does not establish provider support.
- Caller-selected models are not covered by an exhaustive, version-pinned model catalogue. Azure uses an operator deployment name; Ollama uses a local model tag; OpenRouter uses a provider/model identifier.
- Current inference adapters distinguish missing provider usage through an `unknown` cost assessment. Backward-compatible numeric token counters still read as zero when provider usage is absent, so callers should use the structured assessment.
- Six inference adapters have normalized non-streaming tool translators. Ollama only accepts automatic tool choice. Streaming tool-call deltas are unsupported.
- Discovery Engine rejects requests containing tool declarations before dispatch so tool input cannot be silently lost.
- Provider adapters declare no regions by default. The shared region-aware wrapper carries operator-supplied declarations, which do not prove actual processing geography.
- Rate-card coverage is model-dependent; no complete provider catalogue or invoice reconciliation is established here. Discovery Engine's estimated token count does not capture Google Cloud charges.
- No live provider evidence is recorded. Offline tests prove local behavior only.

Official provider docs give these additional constraints for planned paths: Bedrock's model/API availability varies by Region and its `ConverseStream` final metadata contains usage; Mistral offers explicit EU and US endpoints but its global host is not region-specific and some regional features are limited; vLLM and TGI expose OpenAI-compatible chat endpoints, while TGI's docs mark it as maintenance-mode software. Keep TGI version evidence separate from vLLM and do not imply equal upstream maintenance. See the [official-source detail in the canonical matrix](https://github.com/manojmallick/gavio/blob/main/docs/provider-matrix.md#official-contract-facts-for-planned-adapters).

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

All 12 named scenario groups are implemented. Each SDK passes 84 B2 test instances across the six current paths, including separate stream, region, HTTP-status, and cancellation variants. Shared tool-calling vectors pass in all three SDKs. The full JavaScript suite passes 808 tests with 6 skipped, and typecheck, build, and package smoke pass. Python cancellation stops the caller's wait but cannot guarantee the worker-thread transport ends immediately.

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
