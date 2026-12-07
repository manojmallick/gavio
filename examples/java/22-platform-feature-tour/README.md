# 22 - Platform Feature Tour (Java)

An offline walkthrough of the platform surfaces shared with the Python and
JavaScript tours: audited and privacy-aware gateway calls, built-in PII policy
packs, semantic caching, budget reporting, metadata-only runtime events,
OpenTelemetry-style spans and Prometheus metrics, deterministic prompt evals,
tool-runtime analysis, ecosystem adapter payloads, a verified trust bundle, and
a verified runtime readiness profile.

```bash
mvn -q compile exec:java
```

The demo uses Gavio's mock provider. It needs no API key or network access.
