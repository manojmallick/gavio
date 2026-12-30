# LlamaIndex integration

Since: runtime instrumentation handler planned for `4.2.0`

Gavio provides a LlamaIndex `EventHandler` built on the current instrumentation
API. It collects safe lifecycle facts for model calls and agent tool events.
LlamaIndex documents instrumentation as the successor to its legacy callback
module, so this adapter uses instrumentation events.

## Compatibility

The Python extra accepts `llama-index-core` 0.14.x. CI currently tests
`llama-index-core==0.14.26` with Python 3.11 and 3.12. The handler uses public
instrumentation and LLM event types. See the
[framework compatibility matrix](./framework-compatibility.md) for the current
tested versions.

```bash
python -m pip install -e 'packages/gavio-py[llamaindex]'
```

## Attach the event handler

```python
from llama_index.core.instrumentation import get_dispatcher
from gavio.frameworks.llamaindex import GavioLlamaIndexEventHandler

handler = GavioLlamaIndexEventHandler()
dispatcher = get_dispatcher()
dispatcher.add_event_handler(handler)

# Build and run the LlamaIndex application after registering the handler.
# Its emitted safe summaries are available in handler.records.
```

Completed LLM records include event and span IDs, model name when supplied,
duration, and token counts when the LlamaIndex response exposes usage. Agent
tool-call events include the tool name. Query, retrieval, embedding, synthesis,
and agent lifecycle start/end events include event type, IDs, timestamp, and
duration when a matching start event is available. The in-memory record buffer
is bounded to 500 records by default. An optional `on_event` callback receives
the same metadata-only record. Callback failures are counted and isolated from
the LlamaIndex call path. Pending lifecycle starts are bounded as well, so
unmatched start events cannot grow the buffer without limit.

Prompt text, responses, tool arguments, retrieved content, and arbitrary event
fields are never copied. The handler only records the event types and scalar
facts it explicitly supports. It observes LlamaIndex instrumentation. It does
not govern model dispatch or automatically add framework events to the Gavio
Inspector. To enforce Gavio policy on model requests, the LlamaIndex model
implementation must call a configured Gavio Gateway.

The offline sample attaches the handler to a local `MockLLM` and dispatches a
tool-call event with private arguments to verify the privacy boundary.

```bash
PYTHONPATH=packages/gavio-py python examples/integrations/llamaindex/recipe.py
```

See the official [LlamaIndex instrumentation guide](https://developers.llamaindex.ai/python/framework/module_guides/observability/instrumentation/)
and the [event types reference](https://developers.llamaindex.ai/python/framework-api-reference/instrumentation/event_types/).
