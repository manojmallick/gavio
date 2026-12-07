# 05 · Inspector & multi-agent tracing (Java)

Runs an orchestrator → researcher/writer flow through a dev-mode gateway with
the Inspector enabled. Open the local UI while the script waits for Enter:

```bash
mvn -q compile exec:java
```

The Inspector shows request traces, the PII redaction diff, the agent DAG, and
session totals. No API key or external network access is required.
