# Classifier judge batching benchmark

Reproduce the F-EVAL-10 comparison after building the JavaScript SDK:

```sh
cd packages/gavio-js && npm ci && npm run build
cd ../..
node benchmarks/eval-judge-batch/bench.mjs
```

The fixture runs the same 50 classifier cases through a legacy single-request
adapter and a batch adapter. Each adapter call waits 5 ms to model fixed
transport latency. Five alternating samples are measured; the harness reports
median suite time and adapter calls per suite. It uses no live provider and
checks that every case passes.

## Recorded run

2026-12-09 · Gavio 3.2.2 · Node.js v25.6.0 · macOS arm64 · 50 cases · 5 samples

| Path | Adapter calls per suite | Median elapsed time |
|---|---:|---:|
| Single-request adapter | 50 | 290.439 ms |
| Batch adapter | 1 | 7.208 ms |
| Reduction | 98% | 97.52% |

This fixture measures adapter-call count and simulated transport latency. It
does not model prompt-token usage or provider billing; actual cost savings vary
by provider and batch request format. The script emits the measured values as
JSON so another run can replace this recorded result.
