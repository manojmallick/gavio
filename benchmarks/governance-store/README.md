# Strict-budget store round-trip benchmark

This DEV microbenchmark measures a paired `reserve` plus `settle` call against the in-memory strict-budget store and the same-host file journal. It makes no provider calls and uses only fixed synthetic amounts.

The default run follows the G5d restart and sample counts for this store-only comparison. It runs 100 paired warmups, 1,000 measured pairs, and 10 fresh processes per SDK. Pair order is seeded and randomized. Raw samples are preserved in a private run directory with a manifest and checksums.

## Prerequisites

- Python 3.10 or newer with the local Gavio Python source importable
- Node.js and the local JavaScript `dist/` build
- JDK 17 or newer with the local Java core and governance classes already compiled
- A same-host local POSIX filesystem for the journal path

The runner does not install dependencies, call a provider, or contact the network. Build local JavaScript or Java artifacts using the repository's existing offline procedures before running it.

## Run

From the repository root, the default command writes to a new private directory under `/tmp`.

```bash
python3 benchmarks/governance-store/run.py
```

A quick harness check can use smaller counts.

```bash
python3 benchmarks/governance-store/run.py \
  --warmup 2 --iterations 5 --restarts 1
```

The output includes `manifest.json`, one JSON result per process restart, raw `performance.jsonl`, `summary.json`, `report.md`, and `SHA256SUMS.txt`.

## Scope

The measured unit is the store operation pair from reservation admission through settlement. This run does not measure a complete Gateway request, provider transport, durable audit sink, network store, or streaming. The file journal is limited to one host and a local POSIX filesystem. Its replay cost increases with the size of the journal during each restart.

These results cover one deployment choice within G5d. They do not satisfy the full six-variant G5d protocol or support a general latency claim.

## Current local development pilot

On 2026-12-25, the harness ran 100 warmup pairs and 1,000 measured pairs in
one fresh process per SDK on an Apple M4 running macOS 25.5.0. Provider calls
were zero. The runtimes were CPython 3.11.15, Node.js 25.6.0, and OpenJDK
26.0.1. Node 25 and JDK 26 are outside the reviewed runtime matrix, so these
figures are diagnostic evidence only.

| SDK | Store | p50 per pair (µs) | p95 per pair (µs) |
|---|---|---:|---:|
| Python | In-memory | 67.33 | 277.62 |
| Python | File journal | 84,958.42 | 168,543.33 |
| JavaScript | In-memory | 56.12 | 267.42 |
| JavaScript | File journal | 37,441.04 | 78,303.13 |
| Java | In-memory | 38.62 | 200.17 |
| Java | File journal | 55,740.25 | 198,644.83 |

This run does not demonstrate production latency. The file store replays the
growing journal for each reserve and settle call, and its measured p50 is in the
tens of milliseconds on this workload. The raw samples, manifest, and checksums
remain in a private temporary directory. The full protocol still needs 10 fresh
processes per SDK and the remaining five G5d variants.
