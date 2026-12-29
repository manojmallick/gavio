# LangChain Integration

Since: `1.9.0`

The runtime bridge described here is being developed for v4.2.0. It is not in
the published v4.1.0 packages yet. The repository checkout examples below run
against the in-repository SDKs.

Use LangChain for chains, agents, tool orchestration, and memory abstractions.
The v4.2 runtime bridge adds `GavioChatModel`, an optional LangChain chat model
that routes model calls through a configured Gavio `Gateway`. This keeps
provider dispatch inside Gavio's interceptor, residency, routing, and event
pipeline.

```text
LangChain chain/agent -> Gavio runtime -> provider adapter
```

Install the optional Python dependency from a checkout during development.

```bash
python -m pip install -e 'packages/gavio-py[langchain]'
```

After v4.2.0 is published, install `gavio` and `@langchain/core` for JavaScript
applications. The `@langchain/core` peer dependency is optional so the base
Gavio install remains framework-free.

```bash
npm install gavio @langchain/core
```

Python usage:

```python
from gavio.frameworks.langchain import GavioChatModel

model = GavioChatModel(
    gateway=gateway,
    agent_id="support-agent",
    session_id="support-session",
    metadata={"tenant": "acme", "feature": "agent-research"},
)
answer = model.invoke("Summarize the approved sources.")
```

JavaScript usage:

```javascript
import { GavioChatModel } from 'gavio/frameworks/langchain'

const model = new GavioChatModel({
  gateway,
  agentId: 'support-agent',
  sessionId: 'support-session',
  metadata: { tenant: 'acme', feature: 'agent-research' },
})
const answer = await model.invoke('Summarize the approved sources.')
```

The adapter preserves normalized tool calls and usage, and exposes Gavio trace,
provider, model, cost, latency, cache, and interceptor details in response
metadata. Bind tools with LangChain's `bind_tools` or `bindTools` methods.
Text-only content is supported in this first bridge. Multimodal message blocks
fail clearly. Gavio's buffered streaming path applies post-interceptors before
returning text, so this adapter does not provide token-time streaming.

```python
from gavio import integration_metadata

metadata = integration_metadata(
    "langchain",
    tenant="acme",
    feature="agent-research",
    environment="prod",
)
```

Use JSONL for callback workers or OTel spans when model calls should appear in
APM traces. The framework compatibility ranges and CI version matrix are
listed in [Framework compatibility](./framework-compatibility.md).

Offline example:

```bash
python examples/integrations/langchain/gavio_model.py
npm --prefix packages/gavio-js run build
npm --prefix examples/integrations/javascript ci
npm --prefix examples/integrations/javascript run langchain
```
