# Self-hosted vLLM and TGI calls

This example runs a scripted local HTTP server by default. It exercises the
Gavio adapter, request dispatch, response normalization, reported token usage,
and request-ID capture without contacting an inference engine.

From the repository root with Python 3.10 or newer:

```bash
PYTHONPATH=packages/gavio-py python3 examples/python/45-self-hosted-vllm-tgi/self_hosted_chat.py
```

To send a real request to an already-running server, choose `vllm` or `tgi`,
set the matching base URL, and opt in explicitly:

```bash
export GAVIO_SELF_HOSTED_ENGINE=vllm
export GAVIO_SELF_HOSTED_MODEL='your-served-model'
export VLLM_BASE_URL='http://localhost:8000'
GAVIO_SELF_HOSTED_LIVE=1 PYTHONPATH=packages/gavio-py \
  python3 examples/python/45-self-hosted-vllm-tgi/self_hosted_chat.py
```

Use `GAVIO_SELF_HOSTED_ENGINE=tgi` and `TGI_BASE_URL` for TGI. API keys are
optional for local servers. If configured through `VLLM_API_KEY` or
`TGI_API_KEY`, Gavio sends a bearer token. No endpoint region is inferred from
the hostname. Supply explicit endpoint-region declarations in application code
only when the operator can substantiate them.

The JSON output includes assistant text, provider and model names, token counts,
usage basis, cost assessment, and the request ID when available. It reports
provider-reported input and output tokens when the server returns usage. If
usage is absent, Gavio reports `usageBasis: unknown` and does not treat missing
usage as zero cost. Gavio has no self-hosted rate card, so
the cost assessment remains unknown unless the operator provides a pricing
card. Text streaming is supported. Tool calls are supported on non-streaming
completions. Streaming tool-call deltas are rejected before dispatch.

The vLLM server needs a chat template for chat completions, and tool behavior
depends on the served model and server configuration. Hugging Face documents
TGI's Messages API from v1.4.0 and tool support from v1.4.3. TGI is in
maintenance mode upstream, so this adapter lists it as a compatibility
variant. The repository's scripted tests do not establish a tested engine
version or live model compatibility.

## Observed live smokes

The v4.1 candidate completed a live Python call against
`vllm/vllm-openai-cpu:v0.36.0-arm64` with Qwen2.5-0.5B-Instruct. This narrow
smoke used an ARM64 CPU image and does not validate other vLLM configurations.
A separate hosted smoke passed through this Python example against a TGI
v3.3.7 llama.cpp CPU build on x86_64 with `Qwen/Qwen2.5-0.5B-Instruct` at
revision `7ae557604adf67be50417f59c2c2f167def9a775`. TGI returned 29 prompt
tokens and 11 completion tokens, while cost stayed unknown without an operator
rate card. This is one tested pairing. See the [TGI run and evidence
artifact](https://github.com/manojmallick/gavio/actions/runs/52350620177) and
the [v4.1 release plan](../../../docs/release-v4.1.md) for exact limits.
