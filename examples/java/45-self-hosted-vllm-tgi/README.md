# Self-hosted vLLM and TGI calls

The default run starts a scripted local HTTP server and exercises Gavio's
self-hosted adapter, reported usage, cost assessment, and request-ID handling.
It does not contact an inference engine.

```bash
mvn -q compile exec:java
```

To call a real engine, set the runtime, model, and matching URL, then opt in:

```bash
export GAVIO_SELF_HOSTED_ENGINE=vllm
export GAVIO_SELF_HOSTED_MODEL='your-served-model'
export VLLM_BASE_URL='http://localhost:8000'
GAVIO_SELF_HOSTED_LIVE=1 mvn -q compile exec:java
```

TGI uses `GAVIO_SELF_HOSTED_ENGINE=tgi` and `TGI_BASE_URL`. API keys are
optional for local endpoints and can be set with `VLLM_API_KEY` or `TGI_API_KEY`.
The adapter does not infer geography from the hostname. Endpoint regions should
only be declared when the operator can substantiate the endpoint location.

The JSON output includes assistant text, provider and model names, token counts,
usage basis, cost assessment, and the request ID when available. If the server
omits usage, the assessment stays unknown. No self-hosted rate
card is bundled. Non-streaming tool calls are supported; streamed tool-call
deltas are rejected before dispatch. vLLM requires a chat template and tool
behavior depends on model and server configuration. Hugging Face documents the
TGI Messages API from v1.4.0 and tool support from v1.4.3. TGI is in maintenance
mode upstream. Scripted tests do not prove live compatibility with a specific
engine version or model.

## Observed local smoke

The v4.1 candidate completed a live Java call against
`vllm/vllm-openai-cpu:v0.36.0-arm64` with Qwen2.5-0.5B-Instruct. This narrow
result does not validate TGI or other vLLM models and configurations. See the
[v4.1 release plan](../../../docs/release-v4.1.md) for the image digest and
the tested runtime limits.
