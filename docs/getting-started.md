# Getting started

Get a working LLM call through Gavio in under 5 minutes — in whichever language
you use. Every example below runs **as-is** in dev mode (no API key, no network).

- [Install](#install)
- [Hello, gateway (dev mode)](#hello-gateway-dev-mode)
- [Using a real provider](#using-a-real-provider)
- [What happens on each call](#what-happens-on-each-call)
- [Next steps](#next-steps)

---

## Install

| Language | Command |
|---|---|
| Python 3.10+ | `pip install gavio` |
| JavaScript (Node 18+) | `npm install gavio` |
| Java 17+ | add `io.github.manojmallick:gavio-core:4.0.0` (Maven) |

---

## Hello, gateway (dev mode)

Dev mode wires a **mock provider** + **stdout audit** automatically — the whole
pipeline runs in-process.

**Python**
```python
"""Gavio quickstart — PII redaction in dev mode.

Runs with zero setup: no API key, no network. Dev mode wires a mock provider
and a stdout audit sink automatically, so you can watch the whole pipeline.

    pip install gavio
    python quickstart.py
"""

import asyncio

from gavio import Gateway
from gavio.interceptors.pii import PiiGuard


async def main() -> None:
    # Dev mode = MockProvider + stdout audit, all in-process.
    gw = Gateway.builder().dev_mode(True).use(PiiGuard()).build()

    resp = await gw.complete(
        messages=[
            {
                "role": "user",
                "content": "Email jan@example.com about IBAN NL91ABNA0417164300",
            }
        ],
        agent_id="quickstart",
    )

    # The email + IBAN were redacted before the (mock) provider saw them,
    # then restored in the reply.
    print("\nReply    :", resp.content)
    print("PII found:", resp.audit.pii_entity_types)
    print("Fired    :", resp.interceptors_fired)
    print(f"Cost     : ${resp.cost_usd:.6f}   (mock = free)")
    print("Trace    :", resp.trace_id)


if __name__ == "__main__":
    asyncio.run(main())
```

**JavaScript / TypeScript**
```javascript
// Gavio quickstart — PII redaction in dev mode. Plain JavaScript (ESM).
//
// No API key, no network: dev mode wires a mock provider + stdout audit.
//
//   npm install
//   node quickstart.mjs

import { Gateway } from 'gavio'
import { piiGuard } from 'gavio/interceptors/pii'

const gw = new Gateway({ devMode: true }).use(piiGuard())

const r = await gw.complete({
  messages: [
    { role: 'user', content: 'Email jan@example.com about IBAN NL91ABNA0417164300' },
  ],
  agentId: 'quickstart',
})

// The email + IBAN were redacted before the mock provider, then restored.
console.log('\nReply    :', r.content)
console.log('PII found:', r.audit.piiEntityTypes)
console.log('Fired    :', r.interceptorsFired)
console.log('Cost     : $' + r.costUsd.toFixed(6) + '   (mock = free)')
console.log('Trace    :', r.traceId)
```

**Java**
```java
import io.gavio.Gateway;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.interceptors.audit.AuditRecord;
import io.gavio.interceptors.pii.PiiGuard;

/**
 * Gavio quickstart — PII redaction in dev mode.
 *
 * <p>Runs with zero setup: no API key, no network. Dev mode wires a mock
 * provider and a stdout audit sink automatically.
 *
 * <pre>{@code mvn -q compile exec:java}</pre>
 */
public class Quickstart {

    public static void main(String[] args) {
        Gateway gw = Gateway.builder().devMode(true).use(new PiiGuard()).build();

        GavioResponse r = gw.complete(GavioRequest.builder()
                .message("user", "Email jan@example.com about IBAN NL91ABNA0417164300")
                .agentId("quickstart")
                .build()).join();

        // GavioResponse.audit() is typed Object (core avoids an audit-module
        // dependency); cast it to read the structured record.
        AuditRecord audit = (AuditRecord) r.audit();

        System.out.println();
        System.out.println("Reply    : " + r.content());              // PII restored
        System.out.println("PII found: " + audit.piiEntityTypes());
        System.out.println("Fired    : " + r.interceptorsFired());
        System.out.printf("Cost     : $%.6f   (mock = free)%n", r.costUsd());
        System.out.println("Trace    : " + r.traceId());
    }
}
```

All three detect `EMAIL` + `IBAN`, redact them **before** the provider call, and
restore the originals in the response text.

---

## Using a real provider

Set the provider + model and export the matching API key. PII is still scanned
before anything leaves your process.

**Python**
```python
from gavio import Gateway, Provider
from gavio.interceptors.pii import PiiGuard
from gavio.interceptors.audit import AuditInterceptor
from gavio.interceptors.reliability import RetryInterceptor, TimeoutPolicy

gw = (Gateway.builder()
      .provider(Provider.ANTHROPIC)          # reads ANTHROPIC_API_KEY
      .model("claude-sonnet-4-6")
      .use(PiiGuard(sensitivity="strict"))
      .use(AuditInterceptor(sink="stdout://"))
      .use(TimeoutPolicy(timeout_seconds=30))
      .use(RetryInterceptor(max_attempts=3))
      .build())
```

**JavaScript**
```typescript
import { Gateway } from 'gavio'
import { piiGuard } from 'gavio/interceptors/pii'
import { auditInterceptor } from 'gavio/interceptors/audit'
import { retryInterceptor, timeoutPolicy } from 'gavio/interceptors/reliability'

const gw = new Gateway({ provider: 'anthropic', model: 'claude-sonnet-4-6' })
  .use(piiGuard({ sensitivity: 'strict' }))
  .use(auditInterceptor({ sink: 'stdout' }))
  .use(timeoutPolicy({ timeoutMs: 30_000 }))
  .use(retryInterceptor({ maxAttempts: 3 }))
```

**Java**
```java
Gateway gw = Gateway.builder()
    .provider(Provider.ANTHROPIC)              // reads ANTHROPIC_API_KEY
    .model("claude-sonnet-4-6")
    .use(PiiGuard.builder().sensitivity(Sensitivity.STRICT).build())
    .use(AuditInterceptor.builder().sink(new StdoutSink()).build())
    .use(TimeoutPolicy.builder().timeoutSeconds(30).build())
    .use(RetryInterceptor.builder().maxAttempts(3).build())
    .build();
```

`openai`, `gemini`, `azure_openai`, `discovery_engine`, and `ollama` (local,
no key) work the same way. Discovery Engine uses Google OAuth credentials and
supports answer and search modes; see the per-language provider tables and
[configuration reference](configuration.md#discovery-engine--vertex-ai-search-f-adp-05).

---

## What happens on each call

1. A `trace_id` (time-sortable UUID v7) is assigned.
2. **before** hooks run in registration order — PII Guard redacts, etc.
3. Reliability policies (retry / timeout / fallback) wrap the provider call.
4. The provider adapter runs.
5. **after** hooks run in reverse order — PII restore, then audit.
6. You get a `GavioResponse` with `content`, `cost_usd`/`costUsd`, `usage`,
   `interceptors_fired`, and an `audit` record.

See [architecture.md](./architecture.md) for the full lifecycle.

---

## Next steps

- **See the pipeline live** — add `.inspect(True)` / `inspect: true` to the
  builder and open `http://127.0.0.1:7411`: the [Inspector](./inspector.md)
  shows every interceptor's span, the PII redaction diff, and (with
  `agent_id`/`parent_trace_id`) the multi-agent call graph.
- [Architecture](./architecture.md) — the interceptor chain and data model
- [Interceptors](./interceptors.md) — every built-in + writing your own
- Per-language deep guides: [Python](./packages/python.md) · [JavaScript](./packages/javascript.md) · [Java](./packages/java.md)
- [Runnable examples](../examples/) — the same scenarios in all three languages
