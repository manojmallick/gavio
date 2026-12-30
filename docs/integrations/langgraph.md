# LangGraph Integration

Since: `1.9.0`

Use LangGraph for graph state, node execution, checkpointing, and agent
orchestration. Use the `GavioChatModel` adapter from
[LangChain Integration](./langchain.md) for governed model nodes. Each model
call inside the graph uses the configured Gavio Gateway, so the graph's model
steps inherit its policy, residency, routing, and runtime-event behavior.

```text
LangGraph node -> Gavio runtime -> provider/tool result -> next node
```

```python
from gavio import integration_metadata

metadata = integration_metadata(
    "langgraph",
    tenant="acme",
    feature="case-triage",
    workflow="review-graph",
    environment="prod",
)
```

Include `workflow` and graph/node labels in request metadata so Gavio events can
be joined back to graph runs without exporting raw content. Set `agent_id`,
`session_id`, and metadata on `GavioChatModel` to correlate model activity with
the owning agent and application session.

The adapter supports text messages and normalized tool calls. Multimodal
content blocks are rejected with a clear error. Gavio completes its buffered
response and post-interceptor work before returning it to the graph.

See the [framework compatibility matrix](./framework-compatibility.md) for the
LangChain and LangGraph versions exercised by CI.

Offline example:

```bash
python examples/integrations/langgraph/gavio_graph.py
npm --prefix packages/gavio-js run build
npm --prefix examples/integrations/javascript ci
npm --prefix examples/integrations/javascript run langgraph
```
