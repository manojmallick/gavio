# Cost report P5 benchmark

This harness checks whether the missing-grouping warning added to
`gavio cost report` changes report latency or peak process memory. It compares
the exact published Gavio 4.0.0 wheel with a wheel built from the checked-out
candidate source.

## Protocol

- The baseline wheel must match SHA-256
  `66c453e1e89f5717486ec8c45654176cf4bea20ebfb1eec23c26f377b8573c9f`.
- Each input is generated once for 100, 1,000, and 10,000 rows, with 0%, 50%,
  and 100% missing `tenant` dimensions. The input is hashed before and after
  its cell runs. Report totals, group totals, unknown-group rows, warning
  counts, and report hashes are checked before timing.
- Four persistent worker processes are used per run. This excludes process
  startup from request timings. The baseline and candidate are warmed five
  times, then measured in 30 paired blocks with alternating order. Two full
  runs are recorded per cell by default.
- Two additional persistent workers run the same baseline wheel as an A/A
  control. Their latency and peak-memory differences are recorded to help
  distinguish candidate changes from runner noise.
- The report includes p50 and nearest-rank p95 latency, peak RSS, input and
  report hashes, warning counts, and host details. Provider dispatch is zero
  because this command reads a local synthetic audit file.

## Classification

- **PASS** means no run exceeded both p95 thresholds of 10% and 5 ms, and no
  run exceeded the 20% peak-RSS threshold.
- **INCONCLUSIVE** means a threshold was crossed, but the result did not
  reproduce beyond the identical-build control in both full runs. It is not a
  performance pass.
- **REGRESSION** means a p95 or memory threshold was exceeded in both full runs
  and exceeded its corresponding A/A control in both runs. This fails the CI
  job.

The hosted CI run uploads `cost-report-p5.json` as an artifact and writes the
classification and cell-level deltas to the workflow summary. An inconclusive
result keeps the P5 release gate open. It should be rerun on another quiet
host before making a performance claim.

## Run locally

```bash
python3 -m pip download --no-deps --only-binary=:all: --dest /tmp/gavio-p5-baseline gavio==4.0.0
python3 -m pip wheel --no-deps --wheel-dir /tmp/gavio-p5-candidate packages/gavio-py
python3 benchmarks/cost-report-p5/bench.py \
  --baseline-wheel /tmp/gavio-p5-baseline/gavio-4.0.0-py3-none-any.whl \
  --candidate-wheel /tmp/gavio-p5-candidate/gavio-4.1.0-py3-none-any.whl \
  --out /tmp/cost-report-p5.json
```

For a smoke test, `--warmups 1 --blocks 3 --repeats 1` can shorten the run.
Smoke-test output is not evidence for the release gate.
