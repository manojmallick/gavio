# MCP governance

`McpGovernanceInterceptor` (`F-TOOL-09`) protects the MCP tool boundary in
Python, JavaScript, and Java. Add `mcp.server` to each MCP tool definition and
configure the servers the application may call. The interceptor removes tools
from other servers before the provider request, redacts PII and detected
secrets in returned tool-call arguments, and redacts MCP tool results before
they go back into model context.

The interceptor works at Gavio's normalized tool-call boundary. It does not
open an MCP connection or execute a tool. Dispatch the returned, governed tool
call arguments through your MCP client. If a provider returns a call for an
unlisted server, a missing server, or an ambiguous tool name, the interceptor
raises a governance-blocked error.

## Python

```python
from gavio import Gateway
from gavio.interceptors.audit import AuditInterceptor
from gavio.interceptors.pii import McpGovernanceInterceptor

gateway = (
    Gateway.builder()
    .use(AuditInterceptor())
    .use(McpGovernanceInterceptor(allowed_servers=["payments"]))
    .build()
)

response = await gateway.complete(
    messages=[{"role": "user", "content": "Transfer the invoice payment"}],
    tools=[{
        "name": "transfer",
        "description": "Transfer an invoice payment",
        "input_schema": {"type": "object", "properties": {"iban": {"type": "string"}}},
        "mcp": {"server": "payments", "tool": "transfer"},
    }],
)

# Use response.tool_calls[0].arguments with the MCP client. Sensitive values
# are replaced before the response reaches this application boundary.
```

## JavaScript / TypeScript

```typescript
import { Gateway } from 'gavio'
import { AuditInterceptor } from 'gavio/interceptors/audit'
import { McpGovernanceInterceptor } from 'gavio/interceptors/pii'

const gateway = new Gateway()
  .use(new AuditInterceptor())
  .use(new McpGovernanceInterceptor({ allowedServers: ['payments'] }))

const response = await gateway.complete({
  messages: [{ role: 'user', content: 'Transfer the invoice payment' }],
  tools: [{
    name: 'transfer',
    description: 'Transfer an invoice payment',
    input_schema: { type: 'object', properties: { iban: { type: 'string' } } },
    mcp: { server: 'payments', tool: 'transfer' },
  }],
})

// Dispatch response.toolCalls[0].arguments through the MCP client.
```

## Java

```java
import io.gavio.Gateway;
import io.gavio.GavioRequest;
import io.gavio.interceptors.audit.AuditInterceptor;
import io.gavio.interceptors.pii.McpGovernanceInterceptor;
import io.gavio.types.Message;
import java.util.List;
import java.util.Map;
import java.util.Set;

Gateway gateway = Gateway.builder()
    .use(new AuditInterceptor())
    .use(new McpGovernanceInterceptor(Set.of("payments")))
    .build();

var response = gateway.completeWithTools(
    List.of(Message.of("user", "Transfer the invoice payment")),
    List.of(Map.of(
        "name", "transfer",
        "description", "Transfer an invoice payment",
        "input_schema", Map.of("type", "object", "properties", Map.of("iban", Map.of("type", "string"))),
        "mcp", Map.of("server", "payments", "tool", "transfer"))),
    null).join();

// Dispatch response.toolCalls().get(0).arguments() through the MCP client.
```

## Audit record

The audit record includes `mcpCalls` (or `mcp_calls` in Python) when an MCP
decision is made. Each entry contains only the server and tool identifiers,
direction (`call` or `result`), action (`allow`, `deny`, or `redact`), and the
redacted entity types. It never contains raw tool arguments or results. A
blocked call is written with `status: "blocked"` when an `AuditInterceptor` is
registered.

The shared cross-SDK vectors are in
[`test-vectors/mcp-governance/cases.json`](../test-vectors/mcp-governance/cases.json).

## Multiple replicas

Every request gets a fresh `InterceptorContext`. MCP tool bindings and
governance events are stored on that request context, so two independently
constructed `McpGovernanceInterceptor` instances can process interleaved calls
without sticky sessions or a shared per-request state store. Configure each
replica with the same allow-list and policy revision. Gavio does not distribute
policy updates or detect configuration drift between replicas.

Create the `AuditInterceptor` per replica and send its records to an
application-owned shared `AuditSink` when centralized collection is needed.
Records retain MCP server/tool identifiers, the allow/deny/redact action, and
redaction categories, without raw arguments or tool results. Sink durability,
retry behavior, deduplication, and ordering belong to the sink implementation.
Enabling `hashChain` on separate replica-local audit interceptors creates
separate chains. A shared sink alone does not provide one globally ordered
hash chain. Use a central serialized chain writer or verify each replica chain
independently when that property is required.

[`test-vectors/mcp-governance/replicas.json`](../test-vectors/mcp-governance/replicas.json)
defines an interleaved allow, deny, redaction, and recovery schedule. The
Python, JavaScript, and Java unit suites run it with two independent
interceptor configurations and a shared collecting sink. Example 48 runs an
offline scripted demonstration in each SDK. These checks cover request-state
isolation and SDK parity in one process. They do not exercise separate OS
processes, network failures, a real load balancer, or production sink
durability.
