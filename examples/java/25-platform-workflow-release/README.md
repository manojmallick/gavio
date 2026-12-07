# 25 · Platform Workflow Release (Java)

Generates trust and runtime-profile evidence, then builds a metadata-only
platform-workflow release from the local manifest.

```bash
mvn -q compile exec:java
```

No API key, network, database, or running control plane is required. Generated
JSON artifacts are written beside the example.
