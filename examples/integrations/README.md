# Ecosystem integration examples

These examples run offline and show how to label Gavio requests, build
metadata-only adapter payloads, and route framework model calls through a Gavio
Gateway. The runtime examples use mock providers and make no external provider
requests.

| Integration | Example |
|---|---|
| LiteLLM | [`litellm/recipe.py`](./litellm/recipe.py) |
| Portkey | [`portkey/recipe.py`](./portkey/recipe.py) |
| Helicone | [`helicone/recipe.py`](./helicone/recipe.py) |
| Langfuse | [`langfuse/recipe.py`](./langfuse/recipe.py) |
| OpenLIT | [`openlit/recipe.py`](./openlit/recipe.py) |
| promptfoo | [`promptfoo/recipe.py`](./promptfoo/recipe.py) |
| LangChain | [`langchain/recipe.py`](./langchain/recipe.py) |
| LangGraph | [`langgraph/recipe.py`](./langgraph/recipe.py) |
| Vercel AI SDK runtime middleware | [`vercel-ai-sdk/README.md`](./vercel-ai-sdk/README.md) |
| Vercel AI SDK metadata helper | [`vercel-ai-sdk/recipe.py`](./vercel-ai-sdk/recipe.py) |
| LlamaIndex instrumentation | [`llamaindex/README.md`](./llamaindex/README.md) |
| LangChain Gateway model | [`langchain/gavio_model.py`](./langchain/gavio_model.py) |
| LangGraph Gateway node | [`langgraph/gavio_graph.py`](./langgraph/gavio_graph.py) |
| JavaScript LangChain and LangGraph examples | [`javascript/`](./javascript/) |
| OpenAI SDK | [`openai-sdk/recipe.py`](./openai-sdk/recipe.py) |
| Spring AI | [`spring-ai/README.md`](./spring-ai/README.md) |
| Adapter payload tour | [`adapters/recipe.py`](./adapters/recipe.py) |
| Full stack | [`full-stack/integration_stack.py`](./full-stack/integration_stack.py) |
| Production gateway/observability/eval trust app | [`production-gateway-observability-eval/app.py`](./production-gateway-observability-eval/app.py) |
| Production agent/framework handoff trust app | [`production-agent-framework/app.py`](./production-agent-framework/app.py) |

From the repository:

```bash
PYTHONPATH=packages/gavio-py python examples/integrations/litellm/recipe.py
PYTHONPATH=packages/gavio-py python examples/integrations/adapters/recipe.py
PYTHONPATH=packages/gavio-py python examples/integrations/full-stack/integration_stack.py
PYTHONPATH=packages/gavio-py python examples/integrations/production-gateway-observability-eval/app.py
PYTHONPATH=packages/gavio-py python examples/integrations/production-agent-framework/app.py
bash scripts/run-spring-ai-example.sh
bash scripts/run-vercel-ai-sdk-example.sh
python -m pip install -e 'packages/gavio-py[llamaindex]'
PYTHONPATH=packages/gavio-py python examples/integrations/llamaindex/recipe.py
```

Framework runtime examples use optional dependencies and the current in-repo
SDKs:

```bash
python -m pip install -e 'packages/gavio-py[langchain,langgraph,llamaindex]'
python examples/integrations/langchain/gavio_model.py
python examples/integrations/langgraph/gavio_graph.py
npm --prefix packages/gavio-js ci
npm --prefix packages/gavio-js run build
npm --prefix examples/integrations/javascript ci
npm --prefix examples/integrations/javascript run langchain
npm --prefix examples/integrations/javascript run langgraph
```

Framework runtime examples use optional dependencies and the current in-repo
SDKs:

```bash
python -m pip install -e 'packages/gavio-py[langchain,langgraph]'
python examples/integrations/langchain/gavio_model.py
python examples/integrations/langgraph/gavio_graph.py
npm --prefix packages/gavio-js ci
npm --prefix packages/gavio-js run build
npm --prefix examples/integrations/javascript ci
npm --prefix examples/integrations/javascript run langchain
npm --prefix examples/integrations/javascript run langgraph
```

See the [framework compatibility matrix](../../docs/integrations/framework-compatibility.md)
for supported versions and limitations.

The v2.7.0 compatibility matrix is generated from
[`test-vectors/integrations/ecosystem-trust.json`](../../test-vectors/integrations/ecosystem-trust.json)
into [`docs/integrations/compatibility-matrix.json`](../../docs/integrations/compatibility-matrix.json):

```bash
node scripts/gen-ecosystem-trust-matrix.mjs --check
```

Framework versions and stability notes are maintained in
[`docs/integrations/framework-compatibility.md`](../../docs/integrations/framework-compatibility.md).

After installing the current package line, the same scripts run without
`PYTHONPATH`.
