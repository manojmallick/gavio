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
overhead for the Gavio 4.1.0 candidate on this host. They are not provider
latency or throughput, production capacity, failure-rate, savings, or billing
evidence. Compare results only with runs on the same host and runtime
configuration.

## Measured latency

Latency is reported in microseconds per request.

| SDK | Case | p50 | p95 | Mean | Requests / second |
|---|---|---:|---:|---:|---:|
| Python | Weighted primary success | 25.833 | 27.000 | 26.110 | 37,956.35 |
| Python | Rate-limit fallback | 34.250 | 100.459 | 40.132 | 24,831.39 |
| JavaScript | Weighted primary success | 4.791 | 7.041 | 5.375 | 174,430.02 |
| JavaScript | Rate-limit fallback | 15.625 | 19.166 | 16.657 | 58,699.46 |
| Java | Weighted primary success | 9.458 | 32.083 | 14.691 | 68,070.31 |
| Java | Rate-limit fallback | 8.542 | 15.166 | 10.409 | 96,069.55 |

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
