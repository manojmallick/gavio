# G5d release benchmark

This directory is the machine-readable protocol and evidence-bundle validator
for the G5d release study. Python, JavaScript, and Java process adapters cover
all five candidate paths. The full release runner and cross-SDK scaling remain
open. No smoke result is release evidence.

The protocol is in [`spec.json`](spec.json). It records the six variants, the
default ten fresh process restarts with 100 warmups and 1,000 observations, the
separate store-scaling dimensions, required metrics, and proposed counter-only
targets. The stable comparison build is `v4.1.0`. A release bundle must pin the
full 40-character commit IDs for both baseline and v4.2 candidate and use clean
source worktrees.

## Validator development check

```bash
python3 -m pytest -q benchmarks/g5d/test_validate.py benchmarks/g5d/test_scaling.py benchmarks/g5d/test_process_runner.py benchmarks/g5d/test_python_worker.py
node --test benchmarks/g5d/test_javascript_runner.mjs
python3 -m pytest -q benchmarks/g5d/test_java_process_runner.py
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
audit with `fsync`, shared PostgreSQL strict-budget reservation and settlement,
and buffered Gateway streaming. It uses two restarts, one warmup, and two
observations by default. It requires clean worktrees for the `v4.1.0` baseline
tag and candidate commit. The shared-budget variant also requires
`GAVIO_TEST_DATABASE_URL` and `GAVIO_TEST_POSTGRES_SCHEMA` pointing to a schema
with the strict-budget migration applied. Use repeated `--variant` options to
select a smaller subset, as the CI jobs do.

```bash
git worktree add --detach /tmp/g5d-baseline-v4.1.0 v4.1.0
python3 benchmarks/g5d/process_runner.py \
  --baseline-tree /tmp/g5d-baseline-v4.1.0 \
  --candidate-tree . \
  --output /tmp/g5d-python-smoke.json
python3 benchmarks/g5d/validate.py /tmp/g5d-python-smoke.json
```

This Python smoke bundle completes the Python candidate-variant selection, but
omits the JavaScript and Java adapters and the separate scaling study. The report
therefore has `selectedProcessMatrixComplete: true`, `processMatrixComplete:
false`, and `releaseEvidenceEligible: false`. Smoke timing values are
diagnostic only.

For `candidate-shared-budget`, the runner records reservation and settlement
API time per measured request. `lockWaitUs` is the summed wall time of the
PostgreSQL `FOR UPDATE` statements inside each request, including the SQL
round-trip. It describes row-lock acquisition-path time and is not a pure
server-side blocked-wait measurement. `recoveryUs` is the first persisted
totals read after a worker process starts. The selected scope is reused across
fresh candidate processes so later restarts read state written by the earlier
process. `storageBytes` is the combined relation size of the three strict-budget
tables after the measured calls. The dedicated PostgreSQL CI job provisions an
isolated schema, applies the migration, and runs this variant against the
stable baseline and candidate. The fixed upper bound and settled amount are
synthetic fixture values recorded in `spec.json`. They exercise the reservation
and settlement paths and do not represent provider pricing.

## JavaScript process smoke

The JavaScript runner uses a fresh Node process for every stable/candidate pair
and A/A side. Build both SDK source trees first because the worker loads the
compiled ESM package output. The candidate tree must remain clean after build
artifacts are generated. Its five candidate variants mirror the Python paths,
including durable JSONL audit, shared PostgreSQL strict-budget reservation and
settlement, and buffered streaming. The dedicated PostgreSQL CI job runs this
smoke with Node 22 and validates the bundle against the same schema-v2
protocol. The separate Node 18/20/22 CI matrix checks order scheduling and the
SDK build/test suite. These reduced smoke samples establish protocol and
correctness only.

```bash
cd /tmp/g5d-baseline-v4.1.0/packages/gavio-js && npm ci && npm run build
cd /path/to/gavio/packages/gavio-js && npm ci && npm run build
cd /path/to/gavio
GAVIO_TEST_DATABASE_URL=postgresql://... \
GAVIO_TEST_POSTGRES_SCHEMA=gavio_g5d \
node benchmarks/g5d/javascript_process_runner.mjs \
  --baseline-tree /tmp/g5d-baseline-v4.1.0 \
  --candidate-tree . \
  --output /tmp/g5d-javascript-smoke.json
```

`lockWaitUs` sums the measured wall time of PostgreSQL `FOR UPDATE` query
round-trips for a request. `reserveUs` and `settleUs` time their public store
operations, and `recoveryUs` is the first persisted totals read in each fresh
worker. The audit sink performs synchronous `fsync` before returning, so
`shutdownDrainUs` is zero because no audit writes remain queued after the
request completes. Synthetic shared-budget amounts are defined in `spec.json`
and do not represent provider pricing.

## Java process smoke

Build the Java modules needed by the stable and candidate trees before running
the worker. The runner compiles the benchmark worker against the candidate SDK,
then launches a fresh JVM for each baseline/candidate pair and A/A control. It
loads each side's SDK module classes so the stable process exercises the
`v4.1.0` code. The dedicated PostgreSQL CI job builds both trees and runs all
five candidate variants with an isolated schema.

```bash
cd /tmp/g5d-baseline-v4.1.0/packages/gavio-java
mvn -B -q -pl gavio-interceptor-audit,gavio-interceptor-governance -am -DskipTests package
cd /path/to/gavio/packages/gavio-java
mvn -B -q -pl gavio-interceptor-audit,gavio-interceptor-governance -am -DskipTests package
cd /path/to/gavio
GAVIO_TEST_DATABASE_URL=postgresql://... \
GAVIO_TEST_POSTGRES_SCHEMA=gavio_g5d \
python3 benchmarks/g5d/java_process_runner.py \
  --baseline-tree /tmp/g5d-baseline-v4.1.0 \
  --candidate-tree . \
  --output /tmp/g5d-java-smoke.json
```

The worker measures `reserveUs` and `settleUs` around the public strict-budget
store calls. `lockWaitUs` sums PostgreSQL `FOR UPDATE` statement round-trips
inside each request. `recoveryUs` is the first persisted totals read in each
fresh candidate process, and `storageBytes` covers the three strict-budget
tables. The Java audit sink uses its fsync-enabled JSONL mode, which completes
each file force before acknowledging the record. On Linux, peak RSS comes from
`/proc/self/status` high-water data. Platforms without procfs report the
process RSS observed at the end of the run. Reduced smoke timings are
diagnostic only.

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
