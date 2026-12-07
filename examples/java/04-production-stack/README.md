# 04 · Production core stack (Java)

Composes hash-chain audit, PII protection, rate limiting, output guardrails, and
the semantic cache around the mock provider. The repeated request should hit the
cache while still producing a new audit record.

```bash
mvn -q compile exec:java
```

No API key or network access is required.
