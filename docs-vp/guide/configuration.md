---
description: "Environment variables and settings for Gavio: provider keys, Inspector, control-plane cache, audit and event output."
---

# Configuration reference

Gavio is configured in code (the gateway builder) and, for a few settings, with environment variables. The same variable names are read by the Python, JavaScript and Java SDKs.

## Provider credentials

Set the variable that matches your provider and Gavio reads it when the gateway is built. You can also pass the key in code (`api_key=` in Python), which wins over the variable. A missing key raises a `ConfigurationError` that names the variable (for example `ANTHROPIC_API_KEY not set (pass api_key= or set the env var)`).

| Provider | Variables | Default endpoint |
|---|---|---|
| OpenAI | `OPENAI_API_KEY` | `https://api.openai.com/v1` |
| Anthropic | `ANTHROPIC_API_KEY` | `https://api.anthropic.com/v1` |
| Gemini | `GEMINI_API_KEY`, or `GOOGLE_API_KEY` as a fallback | `https://generativelanguage.googleapis.com/v1beta` |
| Azure OpenAI | `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_ENDPOINT` (both required), `AZURE_OPENAI_DEPLOYMENT` | your endpoint |
| Discovery Engine / Vertex AI Search | `DISCOVERY_ENGINE_PROJECT_ID`, `DISCOVERY_ENGINE_ENGINE_ID`, `DISCOVERY_ENGINE_ACCESS_TOKEN` | `https://discoveryengine.googleapis.com` |
| OpenRouter | `OPENROUTER_API_KEY`, optional `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` |
| Ollama (local) | none. Optional `OLLAMA_HOST` | `http://localhost:11434` |
| AWS Bedrock Converse | `AWS_BEARER_TOKEN_BEDROCK`, `AWS_REGION` (or `AWS_DEFAULT_REGION`); both can be supplied in code | `https://bedrock-runtime.{region}.amazonaws.com` |
| Mistral La Plateforme | `MISTRAL_API_KEY`, optional in-code `region` / `baseUrl` | `https://api.mistral.ai/v1` (`global`), `https://api.eu.mistral.ai/v1`, or `https://api.us.mistral.ai/v1` |
| vLLM | optional `VLLM_BASE_URL`, `VLLM_API_KEY` | `http://localhost:8000` |
| TGI | optional `TGI_BASE_URL`, `TGI_API_KEY` | `http://localhost:8080` |
| Mock (dev mode) | none | in process |

Dev mode (`.dev_mode(True)` / `devMode: true`) uses the mock provider and needs no key or network. Never commit keys; keep them in your environment or a secret manager.

For Mistral, use `region="global"`, `"eu"`, or `"us"` in Python and Java,
or `region: 'global' | 'eu' | 'us'` in JavaScript. Only the exact official EU
and US hosts declare inference jurisdiction. The global host and arbitrary
custom base URLs remain region-unknown. Regional inference availability varies
by model and feature. These declarations describe inference routing and do not
establish regional location for account, API-key, billing, or usage-analytics
data. See the [provider matrix](./provider-matrix.md) for the evidence boundary.

Bedrock uses bearer API-key authentication and non-streaming Converse requests.
It does not use the AWS IAM credential chain or SigV4. vLLM and TGI use the
OpenAI-compatible `/v1/chat/completions` endpoint. Region declarations for
self-hosted endpoints are operator supplied. Complete calls support tools,
while text streams reject tools and report estimated token usage. Live
compatibility evidence is limited to the exact CPU/model pairs in the
[provider matrix](./provider-matrix.md).

### Discovery Engine / Vertex AI Search (F-ADP-05)

Set `DISCOVERY_ENGINE_PROJECT_ID` and `DISCOVERY_ENGINE_ENGINE_ID`. The project
falls back to `GOOGLE_CLOUD_PROJECT`; the OAuth bearer token can be supplied
through `DISCOVERY_ENGINE_ACCESS_TOKEN` or `GOOGLE_OAUTH_ACCESS_TOKEN`. You can
pass `project_id` / `projectId`, `engine_id` / `engineId`, and
`access_token` / `accessToken` directly to the adapter as well.

Gavio uses `discovery_engine` as its default model label for this provider. The
adapter calls the Discovery Engine `:answer` endpoint by default. Its defaults
are location `global`, collection `default_collection`, serving config
`default_search`, and citations enabled. Set mode to `search` to call the
`:search` endpoint; search page size defaults to 5. In answer mode, system
messages become the answer-generation preamble and the last user message
becomes the query. Google documents the [answer API](https://docs.cloud.google.com/generative-ai-app-builder/docs/answer)
and [search summaries](https://docs.cloud.google.com/generative-ai-app-builder/docs/get-search-summaries).

OAuth access tokens expire. For automatic refresh, provide a callback called
for each request: `token_provider` in Python or `tokenProvider` in JavaScript
and Java. The adapter returns a `grounding` object with mode, state,
citation/reference counts, and source references (document, title, URI) under
`response.metadata["grounding"]` (Python and JavaScript), or
`response.metadata().get("grounding")` (Java).

Gavio estimates token usage for this provider. Discovery Engine charges are
not token-priced by Gavio, so `cost_usd` / `costUsd` can be zero or an
incomplete estimate; use Google Cloud Billing for actual charges.

## Inspector

The [Inspector](inspector.md) is **off by default**, also in dev mode. Turn it on in code with `.inspect(True)` or with environment variables, no code change needed:

| Variable | Meaning | Default |
|---|---|---|
| `GAVIO_INSPECT` | `1` or `true` enables the Inspector | off |
| `GAVIO_INSPECT_PORT` | Port of the local UI (`0` picks a free port) | `7411` |
| `GAVIO_INSPECT_MODE` | `full`, `redacted` or `metadata` | `full` in dev mode, `metadata` otherwise |

Capture modes:

| Mode | What is captured |
|---|---|
| `full` | Messages, responses and redaction diffs (secrets are still masked). Outside dev mode it needs an explicit opt-in: `InspectorConfig(unsafe_content_capture_ack=True)` |
| `redacted` | The same events, but diffs leave out the original text |
| `metadata` | No content at all; those fields are absent from every event |

Settings you can only change in code (`InspectorConfig`): `bind` (default `127.0.0.1`), `auth_token`, `max_traces` (default `1000`, the size of the in-memory ring buffer) and `start_server`. Binding to anything other than `127.0.0.1`, `localhost` or `::1` requires an `auth_token`, otherwise building the gateway raises `ConfigurationError`.

## Control Plane cache

| Variable | Meaning | Default |
|---|---|---|
| `GAVIO_CACHE_DIR` | Where SDKs keep the cached control-plane runtime config used as a fallback when the control plane is unreachable | `~/.cache/gavio` |

See [Control Plane](control-plane.md).

## Audit and runtime-event output

These are set on the builder, not by environment variable:

| Setting | Example | Result |
|---|---|---|
| Audit sink | `AuditInterceptor(sink="stdout://")` | One JSON record per call on stdout |
| | `AuditInterceptor(sink="jsonl://audit.jsonl")` | One JSON record per call appended to a file |
| Runtime exporter | `.exporter(JsonlRuntimeExporter(stream=f))` | One metadata-only event per line |

Audit records contain metadata and SHA-256 hashes of the prompt and response, never the text. The JSONL files feed [`gavio inspect`, `gavio cost report` and `gavio events convert`](cli.md).

## Test-only variables

`GAVIO_TEST_REDIS_URL` is used by the cache tests when a Redis server is available. You do not need it to use Gavio.
