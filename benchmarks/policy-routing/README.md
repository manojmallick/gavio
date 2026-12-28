# Policy routing benchmark

Measures the local policy-router executor in the three SDKs with scripted
adapters. It reports per-request p50 and p95 for a successful weighted route
and a rate-limited primary followed by a successful fallback. No provider or
network service is contacted.

The benchmark uses three routes, the same request key and seed in each SDK,
one declared EU fixture region, a chat capability requirement, and a caller
estimate cap that excludes the expensive route. The fallback case allows one
attempt per route. Circuit thresholds are set above the number of measured
requests so the test keeps measuring fallback rather than a warmed circuit.

Run from the repository root. Build the candidate JavaScript SDK and install
the Java reactor locally first so the benchmark resolves v4.1.0 before it is
published:

```bash
npm --prefix packages/gavio-js ci
npm --prefix packages/gavio-js run build
mvn -f packages/gavio-java/pom.xml install -DskipTests
PYTHONPATH=packages/gavio-py python3.11 benchmarks/policy-routing/bench.py
(cd benchmarks/policy-routing && npm install --package-lock=false && npm run bench)
mvn -f benchmarks/policy-routing/pom.xml compile exec:java
```

Set `POLICY_ROUTING_ITERATIONS` to change the measured request count. Each SDK
warms up for 500 requests. Results are local synthetic overhead measurements,
not provider throughput, latency, or cost evidence. Compare only runs from the
same host and runtime configuration.
