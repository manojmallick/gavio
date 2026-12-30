# G5d release benchmark

This directory is the machine-readable protocol and evidence-bundle validator
for the G5d release study. Python, JavaScript, and Java process adapters cover
all five candidate paths. The cross-SDK scaling adapters, full release runner,
and release scoring are implemented. The release evidence gate remains open
until a clean, named candidate completes the release-sized run. No smoke result
is release evidence.

The protocol is in [`spec.json`](spec.json). It records the six variants, the
default ten fresh process restarts with 100 warmups and 1,000 observations, the
separate store-scaling dimensions, required metrics, and proposed counter-only
targets. The stable comparison build is `v4.1.0`. A release bundle must pin the
full 40-character commit IDs for both baseline and v4.2 candidate and use clean
source worktrees.

## Validator development check

```bash
python3 -m pytest -q benchmarks/g5d/test_validate.py benchmarks/g5d/test_scaling.py benchmarks/g5d/test_scaling_release_runner.py benchmarks/g5d/test_release_runner.py benchmarks/g5d/test_process_runner.py benchmarks/g5d/test_python_worker.py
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
evidence. The release runner combines all three SDK process bundles and the
cross-SDK scaling bundle, then validates the complete named-candidate artifact.
`releaseEvidenceEligible` describes whether the full, valid release artifact is
present. `releaseDecision` separately reports `pass`, `fail`, or `inconclusive`
for the proposed candidate-metadata latency gates after accounting for A/A
noise. Smoke evidence always has `releaseDecision: not-evaluated`.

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

## Cross-SDK file-journal scaling

The separate scaling runner covers each SDK's `FileStrictBudgetStore` on a
same-host local filesystem. It uses each SDK's journal encoder to create valid
synthetic prior reservations, checks recovered and final totals, and measures
lock wait, reserve, settle, recovery, storage growth, throughput, and tail
latency. The complete matrix contains 36 conditions across Python, JavaScript,
and Java, journal sizes 0, 1,000, 10,000, and 100,000, and 1, 8, and 32
workers. Scaling records are separate from end-to-end request timing.

Run the preflight on the same clean source commit, machine, and runtime intended
for the study. It uses one iteration per worker for every condition to estimate
the complete matrix's wall time and writes the proposed iteration count plus a
checksum to the preflight file. It records Python, Node.js, and Java versions,
host details, and the candidate commit. The preflight uses one-hour file-lock
timeouts so large-journal replay is measured instead of being cut off by a
short application default.

```bash
python3 benchmarks/g5d/scaling_release_runner.py preflight \
  --output /tmp/g5d-scaling-preflight.json \
  --target-seconds 3600
```

Review the preflight report, then run with the declared budget. The runner
rejects a changed preflight checksum, host/runtime mismatch, incomplete matrix,
or a study whose minimum sample budget exceeds the target duration.

```bash
python3 benchmarks/g5d/scaling_release_runner.py run \
  --preflight /tmp/g5d-scaling-preflight.json \
  --output-dir /tmp/g5d-scaling-runs \
  --output /tmp/g5d-scaling-results.json
```

The output contains `scalingPreflight` and `scalingRuns`, the fields retained in
the main evidence bundle. A reduced smoke runs 3 seeded entries and 2 workers
in each SDK. It verifies adapter correctness and is intended for CI. Its
results are never release evidence.

```bash
python3 benchmarks/g5d/scaling_release_runner.py smoke \
  --output-dir /tmp/g5d-scaling-smoke
```

The 100,000-entry condition can take substantial time because each operation
replays the journal. Review the measured preflight and proposed sample budget
before starting the full study. Increase `--target-seconds` if the complete
matrix cannot fit the initial budget.

## Full release run

The release runner requires a frozen candidate and these prerequisites.

- A clean baseline worktree at the `v4.1.0` tag and a clean, named candidate
  worktree at the exact candidate commit.
- Python dependencies installed with the `dev` and `postgres` extras.
- The baseline and candidate JavaScript packages installed and built with
  `npm ci && npm run build`.
- The baseline and candidate Java packages built with Maven for the audit and
  governance modules and their dependencies.
- Python 3.10, 3.11, or 3.12, Node.js 18, 20, or 22, and Java 17 or 21.
- `GAVIO_TEST_DATABASE_URL` and an isolated
  `GAVIO_TEST_POSTGRES_SCHEMA` with the strict-budget migration applied.
- A reviewed cross-SDK scaling preflight from the same commit, host, and
  runtimes.

Create the tagged baseline worktree and build both sides before running the
scaling preflight. Keep its file and all result paths outside the candidate
worktree.

```bash
git worktree add --detach /tmp/g5d-baseline-v4.1.0 v4.1.0
python3 -m pip install -e "packages/gavio-py[dev,postgres]"
(cd /tmp/g5d-baseline-v4.1.0/packages/gavio-js && npm ci && npm run build)
(cd packages/gavio-js && npm ci && npm run build)
(cd /tmp/g5d-baseline-v4.1.0/packages/gavio-java && mvn -B -q -pl gavio-interceptor-audit,gavio-interceptor-governance -am -DskipTests package)
(cd packages/gavio-java && mvn -B -q -pl gavio-interceptor-audit,gavio-interceptor-governance -am -DskipTests package)
python3 benchmarks/g5d/scaling_release_runner.py preflight \
  --output /tmp/g5d-scaling-preflight.json \
  --target-seconds 3600
```

After reviewing the preflight, run the full release matrix with a clear
candidate label. The evidence bundle is written only after all SDK runs and
artifact validation succeed.

```bash
GAVIO_TEST_DATABASE_URL=postgresql://... \
GAVIO_TEST_POSTGRES_SCHEMA=gavio_g5d \
python3 benchmarks/g5d/release_runner.py \
  --baseline-tree /tmp/g5d-baseline-v4.1.0 \
  --candidate-tree . \
  --candidate-name v4.2.0-rc.1 \
  --scaling-preflight /tmp/g5d-scaling-preflight.json \
  --output /tmp/g5d-release-evidence.json
```

This full run includes 10 fresh process restarts per SDK and candidate variant,
100 warmups and 1,000 observations per process, the A/A controls, and the
predeclared scaling matrix. It can take hours. The runner refuses dirty or
unpinned source trees, out-of-matrix runtimes, missing SDK builds, a mismatched
preflight, and an output path inside the candidate tree. Reduced CI smoke runs
test execution and artifact shape only.
