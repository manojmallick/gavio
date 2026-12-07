#!/usr/bin/env node
// F-DOC-10: generate Inspector benchmark settings/budgets and reject harness drift.
//
//   node scripts/gen-inspector-docs.mjs
//   node scripts/gen-inspector-docs.mjs --check

import { readFileSync, writeFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const specPath = 'benchmarks/inspector/spec.json'
const readmePath = 'benchmarks/inspector/README.md'
const begin = '<!-- BEGIN GENERATED INSPECTOR BENCHMARK CONFIG -->'
const end = '<!-- END GENERATED INSPECTOR BENCHMARK CONFIG -->'

const harnesses = [
  'benchmarks/inspector/bench.py',
  'benchmarks/inspector/bench.mjs',
  'packages/gavio-java/gavio-core/src/test/java/io/gavio/inspector/InspectorOverheadBench.java',
]

const numericConstants = {
  SIMULATED_DELAY_MS: 'simulatedDelayMs',
  WARMUP: 'warmupIterations',
  ITERATIONS: 'measuredIterations',
  METADATA_BUDGET_PCT: 'modes.metadata.ciBudgetPct',
  FULL_BUDGET_PCT: 'modes.full.ciBudgetPct',
}

function valueAt(spec, path) {
  return path.split('.').reduce((value, key) => value[key], spec)
}

export function checkHarnessSettings(spec, sources) {
  const errors = []
  for (const [file, source] of Object.entries(sources)) {
    for (const [constant, path] of Object.entries(numericConstants)) {
      const match = new RegExp(`\\b${constant}\\s*=\\s*([0-9]+(?:\\.[0-9]+)?)`).exec(source)
      if (match === null) {
        errors.push(`${file}: cannot find ${constant}`)
      } else if (Number(match[1]) !== valueAt(spec, path)) {
        errors.push(`${file}: ${constant}=${match[1]} disagrees with ${specPath} (${valueAt(spec, path)})`)
      }
    }
  }
  return errors
}

export function buildConfigBlock(spec) {
  const delayUs = spec.simulatedDelayMs * 1000
  const lines = [
    begin,
    `Harness settings: fixed simulated provider delay ${spec.simulatedDelayMs} ms; ${spec.warmupIterations} warm-up requests and ${spec.measuredIterations} measured requests per mode.`,
    `The steady-state targets and looser CI thresholds are sourced from [\`${specPath}\`](./spec.json) and checked against the Python, JavaScript, and Java harness constants. The CI threshold is a share of the ${delayUs} µs simulated provider call.`,
    '',
    '| Mode | Steady-state target | CI threshold |',
    '|---|---:|---:|',
    `| \`metadata\` | < ${spec.modes.metadata.steadyStateBudgetPct}% p50 | < ${spec.modes.metadata.ciBudgetPct}% (${(delayUs * spec.modes.metadata.ciBudgetPct / 100).toFixed(0)} µs) |`,
    `| \`full\` | < ${spec.modes.full.steadyStateBudgetPct}% p50 | < ${spec.modes.full.ciBudgetPct}% (${(delayUs * spec.modes.full.ciBudgetPct / 100).toFixed(0)} µs) |`,
    end,
  ]
  return lines.join('\n')
}

export function renderReadme(readme, spec) {
  const start = readme.indexOf(begin)
  const stop = readme.indexOf(end)
  if (start === -1 || stop === -1 || stop < start) {
    throw new Error(`${readmePath} must contain the generated Inspector config markers`)
  }
  const afterEnd = stop + end.length
  return `${readme.slice(0, start)}${buildConfigBlock(spec)}${readme.slice(afterEnd)}`
}

function main() {
  const spec = JSON.parse(readFileSync(resolve(root, specPath), 'utf8'))
  const sources = Object.fromEntries(harnesses.map((file) => [file, readFileSync(resolve(root, file), 'utf8')]))
  const errors = checkHarnessSettings(spec, sources)
  if (errors.length > 0) {
    console.error(errors.map((error) => `- ${error}`).join('\n'))
    process.exitCode = 1
    return
  }

  const file = resolve(root, readmePath)
  const current = readFileSync(file, 'utf8')
  const expected = renderReadme(current, spec)
  if (process.argv.includes('--check')) {
    if (expected !== current) {
      console.error(`${readmePath} is out of date. Run: node scripts/gen-inspector-docs.mjs`)
      process.exitCode = 1
      return
    }
    console.log(`${readmePath} matches ${specPath} and all three harnesses.`)
  } else {
    writeFileSync(file, expected)
    console.log(`updated generated Inspector config in ${readmePath}`)
  }
}

if (process.argv[1] !== undefined && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main()
}
