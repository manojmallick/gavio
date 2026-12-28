# Policy-routing benchmark results

**Run date:** 2026-12-28  
**Host:** Apple M4, arm64, macOS 26.5.2  
**Python:** 3.11.15  
**Node.js:** 25.6.0  
**Java:** OpenJDK 26.0.1

This is one serial local run of the synthetic policy-router benchmark. Each
SDK used 500 warmup requests and 5,000 measured requests per case, with the
same route fixture, seed, request key, and operator cost estimate. There was no
provider or network call. The values describe in-process policy-routing
overhead on this host. They are not provider latency or throughput, production
capacity, failure-rate, savings, or billing evidence. Compare results only
with runs on the same host and runtime configuration.

## Measured latency

Latency is reported in microseconds per request.

| SDK | Case | p50 | p95 | Mean | Requests / second |
|---|---|---:|---:|---:|---:|
| Python | Weighted primary success | 30.000 | 78.458 | 37.912 | 26,124.47 |
| Python | Rate-limit fallback | 49.250 | 177.667 | 69.072 | 14,430.80 |
| JavaScript | Weighted primary success | 4.792 | 6.917 | 5.442 | 172,565.53 |
| JavaScript | Rate-limit fallback | 15.375 | 20.083 | 16.527 | 59,149.14 |
| Java | Weighted primary success | 18.250 | 51.708 | 26.055 | 38,380.02 |
| Java | Rate-limit fallback | 16.333 | 32.834 | 18.286 | 54,687.99 |

## Case behavior

Both cases required chat capability, declared one fixture region, and applied
the same caller-supplied estimated-cost cap. The expensive route was excluded
with `estimated_cost_over_limit` in all SDKs. The weighted-success case
selected `primary`, made one adapter call per request, and had no retry. The
fallback case received a scripted rate limit from `primary`, selected
`backup`, and made two adapter calls with one retry per request. Counts include
the 500 warmup requests.

| SDK | Case | Primary calls | Backup calls | Attempts / measured request | Retries / measured request |
|---|---|---:|---:|---:|---:|
| Python | Weighted primary success | 5,500 | 0 | 1 | 0 |
| Python | Rate-limit fallback | 5,500 | 5,500 | 2 | 1 |
| JavaScript | Weighted primary success | 5,500 | 0 | 1 | 0 |
| JavaScript | Rate-limit fallback | 5,500 | 5,500 | 2 | 1 |
| Java | Weighted primary success | 5,500 | 0 | 1 | 0 |
| Java | Rate-limit fallback | 5,500 | 5,500 | 2 | 1 |

## Reproduction

Use the commands in [README.md](./README.md). Run each SDK serially and leave
`POLICY_ROUTING_ITERATIONS` unset to reproduce the 5,000-request measurement.
Runtime scheduling, thermal state, and background host load can affect these
microbenchmarks. This result is an initial local baseline, not a cross-host
comparison or a release performance guarantee.
