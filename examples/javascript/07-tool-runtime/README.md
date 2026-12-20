# 07 - Tool Runtime (JavaScript)

Validates tool-result context before it re-enters model context: output schema,
freshness, conflicts, confidence, and provenance. **No API key, no network**.

```bash
npm install
node tool-runtime.mjs
```

The example analyzes conflicting tool results, demonstrates MCP argument
redaction, then configures the gateway with tool-runtime checks and a per-server
MCP allow-list.

See also: [Tool Runtime guide](../../../docs/interceptors.md#tool-runtime-f-tool-01020304) ·
[MCP governance guide](../../../docs/mcp-governance.md)
