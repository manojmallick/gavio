# G5d release benchmark

This directory is the machine-readable protocol and evidence-bundle validator
for the G5d release study. The full process runner and SDK adapters are still
being implemented. No result from a smoke test is release evidence.

The protocol is in [`spec.json`](spec.json). It records the six variants, the
default ten fresh process restarts with 100 warmups and 1,000 observations, the
separate store-scaling dimensions, required metrics, and proposed counter-only
targets. The stable comparison build is `v4.1.0`. A release bundle must pin the
full 40-character commit IDs for both baseline and v4.2 candidate and use clean
source worktrees.

## Validator development check

```bash
python3 -m pytest -q benchmarks/g5d/test_validate.py benchmarks/g5d/test_scaling.py benchmarks/g5d/test_process_runner.py benchmarks/g5d/test_python_worker.py
```

The validator expects a bundle with a `manifest`, plus a baseline and candidate
process entry for every SDK, candidate variant, and restart. Both entries share
the same `pairId` and `pairOrder`, and the baseline process is repeated for each
candidate comparison. This keeps randomized pair ordering auditable instead of
reusing one baseline sample set across unrelated pairs. One identical-binary
A/A control is also required per SDK and restart. Each process entry carries
raw observation arrays, a fixture digest, a source commit, and correctness
self-checks. The validator derives a balanced order from the manifest seed and
checks both sides of each pair against it. The manifest includes a canonical
JSON SHA-256 digest over all
process, A/A, and scaling raw samples.
The durable-audit variant must report `fsyncEnabled: true` and zero dropped
records. The streaming
variant reports provider first chunk, first caller-visible event, and complete
stream separately.

The validator emits nearest-rank p50/p95/p99 summaries, throughput and resource
summaries, restart-level p50/p95 deltas against the stable build, A/A noise
classifications, and provisional target results. A complete smoke bundle
validates the artifact shape only and is always marked ineligible as release
evidence. The full evidence run remains open until the process runner, three
SDK adapters, cross-SDK scaling, and full release scoring are complete. A
release-mode bundle remains ineligible until those execution and scoring gates
are independently verified.

## Python process smoke

The Python smoke runner launches a fresh process for each selected baseline and
candidate side. It covers direct mock, candidate metadata-only, durable local
audit with `fsync`, and buffered Gateway streaming. It uses two restarts, one
warmup, and two observations by default. It requires clean worktrees for the
`v4.1.0` baseline tag and candidate commit.

```bash
git worktree add --detach /tmp/g5d-baseline-v4.1.0 v4.1.0
python3 benchmarks/g5d/process_runner.py \
  --baseline-tree /tmp/g5d-baseline-v4.1.0 \
  --candidate-tree . \
  --output /tmp/g5d-python-smoke.json
python3 benchmarks/g5d/validate.py /tmp/g5d-python-smoke.json
```

This smoke bundle is intentionally partial. It omits the PostgreSQL shared-
budget variant and the JavaScript and Java adapters. The report therefore has
`selectedProcessMatrixComplete: true`, `processMatrixComplete: false`, and
`releaseEvidenceEligible: false`. Smoke timing values are diagnostic only.

## File-journal scaling preflight

The separate scaling runner covers the Python `FileStrictBudgetStore` on a
same-host local filesystem. It creates valid synthetic prior reservations with
the Python SDK's journal encoder, checks the recovered totals, and measures
lock wait, reserve, settle, recovery, storage, and tail latency. It does not
claim cross-SDK scaling evidence.

Run the full 12-condition preflight on the same clean source commit, machine,
and runtime intended for the study. It uses one iteration per worker to
estimate a budget and writes the proposed iteration count plus a checksum to
the preflight file.

```bash
python3 benchmarks/g5d/scaling.py preflight \
  --output /tmp/g5d-scaling-preflight.json \
  --target-seconds 3600
```

Review the preflight report, then run with the declared budget. The runner
rejects a changed preflight checksum, host/runtime mismatch, incomplete matrix,
or a study whose minimum sample budget exceeds the target duration.

```bash
python3 benchmarks/g5d/scaling.py run \
  --preflight /tmp/g5d-scaling-preflight.json \
  --output-dir /tmp/g5d-scaling-runs \
  --output /tmp/g5d-scaling-results.json
```

The run output contains `scalingPreflight` and `scalingRuns`, which are the
corresponding fields for the main evidence bundle. The six-variant process
runner that assembles that bundle is still open. The 100,000-entry preflight
can be expensive because each operation replays the whole journal. Do not
start the full run until the measured preflight and its sample budget have
been reviewed.
