# Framework compatibility

This matrix describes the optional runtime bridge in the v4.2 development line.
The bridge is tested with scripted Gavio providers and makes no live-provider
or billing claim.

| Framework | Python support | JavaScript support | CI coverage |
|---|---|---|---|
| LangChain core | [`langchain-core`](https://pypi.org/project/langchain-core/) 1.x | [`@langchain/core`](https://www.npmjs.com/package/@langchain/core) 1.3.0 or later in 1.x | Python 1.0.0 and JavaScript 1.3.0 minimums, plus current 1.x |
| LangGraph | [`langgraph`](https://pypi.org/project/langgraph/) 1.x | [`@langchain/langgraph`](https://www.npmjs.com/package/@langchain/langgraph) 1.x | Minimum 1.0.0 and current 1.x |

The currently resolved upper-end versions recorded for this change are
`langchain-core` 1.9.8, `langgraph` 1.3.6, `@langchain/core` 1.5.7, and
`@langchain/langgraph` 1.8.2. The JavaScript example lockfile pins its resolved
versions. Python's CI installs the minimum versions and the current versions
available from the package index.

Gavio's Python core package has no mandatory LangChain or LangGraph dependency.
The repository checkout uses the following command.

```bash
python -m pip install -e 'packages/gavio-py[langchain,langgraph]'
```

After v4.2.0 is published, install
`gavio[langchain]` for the adapter and add `gavio[langgraph]` when using
LangGraph. JavaScript consumers install `@langchain/core` and
`@langchain/langgraph` in their application. Both examples use the offline mock
provider by default.

The v4.2 bridge currently supports text message content, normalized tool calls,
usage metadata, Gavio trace metadata, and framework cancellation signals when
the framework supplies them to the model invocation. Multimodal content blocks
are explicitly unsupported. Gavio's post-interceptor safety contract buffers
provider streaming output, so token-time streaming is not claimed.
