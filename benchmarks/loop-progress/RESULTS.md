# Loop progress benchmark results

## Scope

This is a deterministic DEV conformance check for the shared loop-guard state and evaluator. It
does not call an external model, execute a tool, or establish that a caller's progress signal is
truthful. Each SDK test simulates 40 progress-making repeated-poll sequences and 40 stalled
repeated-poll sequences. The progress-making sequences each contain eight calls with an increasing
counter. Stalled sequences retain one counter value. Each call otherwise requests the same tool
with the same arguments.

## Results

| Behavior | Step cap only, 12 calls | Existing repeated-call guard, no progress signal | Progress-aware candidate |
|---|---:|---:|---:|
| Progress-making sequences stopped within their eight planned calls | 0 / 40 | 40 / 40, at attempt 4 | 0 / 40 |
| Stalled sequences stopped | 0 / 40 before attempt 13 | 40 / 40, before attempt 4 | 40 / 40, before attempt 4 |
| Provider attempts before intervention on a stalled sequence | 12 | 3 | 3 |
| Recovery after a later increasing signal | Not applicable | Not available through this signal | 40 / 40 integration-test recoveries admitted |

Equal or lower progress counters leave repeat counts unchanged. Increasing counters clear only
repeat counts. Step and cost totals remain intact. These counts describe the fixed synthetic
fixtures and are not an estimate of production false-stop rates.

## Reproduction

Run from the repository root with locally available dependencies:

```bash
PYTHONPATH=packages/gavio-py python3.11 -m pytest -q \
  packages/gavio-py/tests/unit/test_loop_guard.py \
  packages/gavio-py/tests/unit/test_loop_guard_vectors.py
pnpm --dir packages/gavio-js exec vitest run tests/unit/loop-guard.test.ts
cd packages/gavio-java
mvn -o -pl gavio-interceptor-reliability -am test \
  -Dtest=LoopGuardTest,LoopGuardVectorsTest \
  -Dsurefire.failIfNoSpecifiedTests=false
```

The sequence comparisons live in each SDK's loop-guard tests. Each SDK also runs the gateway
integration case that verifies progress signals, explicit blocked status, prior-attempt references
and recovery after a counter increase.
