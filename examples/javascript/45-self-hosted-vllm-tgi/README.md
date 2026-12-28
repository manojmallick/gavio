# Self-hosted vLLM and TGI calls

The default script runs a scripted local HTTP server and exercises the Gavio
adapter, provider request, usage normalization, cost assessment, and request-ID
capture. It does not contact an inference engine.

```bash
npm install
npm start
```

For a real request, configure an already-running server and explicitly opt in:

```bash
export GAVIO_SELF_HOSTED_ENGINE=vllm
export GAVIO_SELF_HOSTED_MODEL='your-served-model'
export VLLM_BASE_URL='http://localhost:8000'
GAVIO_SELF_HOSTED_LIVE=1 npm start
```

Use `GAVIO_SELF_HOSTED_ENGINE=tgi` and `TGI_BASE_URL` for TGI. Local servers
can run without an API key. `VLLM_API_KEY` and `TGI_API_KEY` are optional bearer
credentials. Gavio does not infer geography from a hostname. Endpoint-region
declarations must come from the operator.

The JSON output includes assistant text, provider and model names, token counts,
usage basis, cost assessment, and the request ID when available.
Provider-reported usage is shown when present. Missing usage stays unknown, and
the adapter does not invent a self-hosted price. Non-streaming tool calls are
supported, while streamed tool-call deltas are rejected before dispatch. vLLM
requires a model chat template and tool support depends on the model/server
configuration. Hugging Face documents TGI Messages API support from v1.4.0 and
tool support from v1.4.3. The TGI project is in maintenance mode. Scripted
tests do not establish a live engine version or model compatibility.

## Observed live smokes

The v4.1 candidate completed a live JavaScript call and text-stream smoke
against `vllm/vllm-openai-cpu:v0.36.0-arm64` with Qwen2.5-0.5B-Instruct. This
narrow smoke used an ARM64 CPU image and does not validate other vLLM
configurations. A separate hosted TGI v3.3.7 smoke passed through Python
example 45 on x86_64 with `Qwen/Qwen2.5-0.5B-Instruct` at revision
`7ae557604adf67be50417f59c2c2f167def9a775`. The TGI smoke does not validate
this JavaScript example against TGI. See the [TGI run and evidence
artifact](https://github.com/manojmallick/gavio/actions/runs/52350620177) and
the [v4.1 release plan](../../../docs/release-v4.1.md) for exact limits.
