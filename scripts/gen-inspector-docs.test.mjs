import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { buildConfigBlock, checkHarnessSettings, renderReadme } from './gen-inspector-docs.mjs'

const spec = JSON.parse(readFileSync(new URL('../benchmarks/inspector/spec.json', import.meta.url), 'utf8'))
const harnessSource = (metadataBudget = spec.modes.metadata.ciBudgetPct) => `
SIMULATED_DELAY_MS = ${spec.simulatedDelayMs}
WARMUP = ${spec.warmupIterations}
ITERATIONS = ${spec.measuredIterations}
METADATA_BUDGET_PCT = ${metadataBudget}
FULL_BUDGET_PCT = ${spec.modes.full.ciBudgetPct}
`

test('all three harnesses match the shared settings and CI budgets', () => {
  const sources = Object.fromEntries(['python', 'javascript', 'java'].map((sdk) => [sdk, harnessSource()]))
  assert.deepEqual(checkHarnessSettings(spec, sources), [])
})

test('a harness budget drift is reported against the shared spec', () => {
  const sources = { 'bench.py': harnessSource(12), 'bench.mjs': harnessSource(), 'InspectorOverheadBench.java': harnessSource() }
  assert.deepEqual(checkHarnessSettings(spec, sources), [
    'bench.py: METADATA_BUDGET_PCT=12 disagrees with benchmarks/inspector/spec.json (10)',
  ])
})

test('generated table contains configured workload and threshold values', () => {
  const block = buildConfigBlock(spec)
  assert.match(block, /fixed simulated provider delay 5 ms/)
  assert.match(block, /20 warm-up requests and 200 measured requests/)
  assert.match(block, /< 10% \(500 µs\)/)
  assert.match(block, /< 25% \(1250 µs\)/)
})

test('README generator replaces only the marked block', () => {
  const readme = `Before\n<!-- BEGIN GENERATED INSPECTOR BENCHMARK CONFIG -->\n<!-- END GENERATED INSPECTOR BENCHMARK CONFIG -->\nAfter\n`
  const generated = renderReadme(readme, spec)
  assert.match(generated, /^Before\n<!-- BEGIN GENERATED INSPECTOR BENCHMARK CONFIG -->/)
  assert.match(generated, /<!-- END GENERATED INSPECTOR BENCHMARK CONFIG -->\nAfter\n$/)
  assert.equal((generated.match(/<!-- BEGIN GENERATED INSPECTOR BENCHMARK CONFIG -->/g) ?? []).length, 1)
})
