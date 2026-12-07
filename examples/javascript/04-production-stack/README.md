# 04 · Production core stack (JavaScript)

Composes hash-chain audit, PII protection, rate limiting, output guardrails, and
the semantic cache around the mock provider. The repeated request should hit the
cache while still producing a new audit record.

```bash
npm install gavio@3.2.2
node stack.mjs
```

No API key or network access is required.
