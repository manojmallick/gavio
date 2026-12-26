# 05 · Inspector & multi-agent tracing (Java)

Runs an orchestrator → researcher/writer flow through a dev-mode gateway with
the Inspector enabled. Open the local UI while the script waits for Enter:

```bash
mvn -q compile exec:java
```

The Inspector shows request traces, the PII redaction diff, the agent DAG, and
session totals. Open a trace and check **Provider calls** for each attempt's
model version, attempt ID, provider duration, input/output/total token counts,
and usage basis. MockProvider labels its token counts `estimated-from-text`, so
the associated cost assessment is a diagnostic estimate. No API key or external
network access is required.

See also: [Inspector guide](../../../docs/inspector.md)
