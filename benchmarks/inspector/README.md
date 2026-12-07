# Inspector overhead benchmarks

Enforces the Inspector performance budget from `INSPECTOR_PLAN.md` §13
(`F-DX-09`): observation must never meaningfully slow a request.

## Methodology

Each harness measures per-request latency through a real gateway in three
configurations, identical across the three SDKs:

| Configuration | What runs |
|---|---|
| `disabled` (baseline) | No inspector — emission is a no-op branch |
| `metadata` | Bus + ring buffer + emitter, content-free events |
| `full` | Same, plus content capture and mutation-diff computation |

- The provider is a **MockProvider padded with a fixed delay**, so
  overhead is measured against a realistic (if fast) provider call rather
  than a microsecond-scale mock.
- One **mutating interceptor** runs in every configuration, so `full` mode
  pays for its diff computation and the baseline pays the same chain cost.
- **No HTTP server** — the budget covers the request hot path (emit +
  assemble), not serving the UI.
- p50/p95 are reported in µs; overhead = `p50(mode) − p50(disabled)`, expressed
  as a percentage of the simulated call.

## Budgets

Disabled mode is the no-inspector baseline. The CI thresholds deliberately
allow shared-runner noise; a breach indicates a structural regression. The
settings and budget table below are generated from `spec.json`; CI checks the
generated block against that file and the three executable harnesses.

<!-- BEGIN GENERATED INSPECTOR BENCHMARK CONFIG -->
Harness settings: fixed simulated provider delay 5 ms; 20 warm-up requests and 200 measured requests per mode.
The steady-state targets and looser CI thresholds are sourced from [`benchmarks/inspector/spec.json`](./spec.json) and checked against the Python, JavaScript, and Java harness constants. The CI threshold is a share of the 5000 µs simulated provider call.

| Mode | Steady-state target | CI threshold |
|---|---:|---:|
| `metadata` | < 1% p50 | < 10% (500 µs) |
| `full` | < 5% p50 | < 25% (1250 µs) |
<!-- END GENERATED INSPECTOR BENCHMARK CONFIG -->

Each harness prints the measured results as JSON and exits non-zero on a
threshold breach. Use that run's output for current measurements; this guide
does not carry a hand-copied local benchmark snapshot.

## Running

```bash
# Python (needs the SDK importable — pip install -e packages/gavio-py[dev] or run in-repo)
python3 benchmarks/inspector/bench.py

# JavaScript (needs the built SDK)
cd packages/gavio-js && npm ci && npm run build && cd ../..
node benchmarks/inspector/bench.mjs

# Java (excluded from the default surefire run; invoked explicitly)
cd packages/gavio-java && mvn -pl gavio-core test -Dtest=InspectorOverheadBench
```

Each harness prints a JSON summary and exits non-zero on a threshold breach.
CI runs all three in the `benchmarks` job on every PR.
