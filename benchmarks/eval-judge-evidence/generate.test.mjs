import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

import { buildReport } from './generate.mjs'

const fixtures = readFileSync(new URL('./fixtures.json', import.meta.url), 'utf8')
const calibration = readFileSync(
  new URL('../../test-vectors/prompts/classifier-rubric-calibration.json', import.meta.url),
  'utf8',
)
const checkedIn = readFileSync(new URL('./latest.json', import.meta.url), 'utf8')

test('recorded fixture evidence has deterministic agreement and cost arithmetic', () => {
  const report = buildReport(fixtures, calibration)
  assert.deepEqual(report.tiers.map((tier) => tier.tier), ['deterministic', 'classifier', 'criteria', 'frontier'])
  assert.deepEqual(report.tiers.map((tier) => tier.agreementRate), [1, 0.75, 0.75, 1])
  assert.deepEqual(report.tiers.map((tier) => tier.costPer1000CasesUsd), [0, 2.2, 12.5, 50])
  assert.equal(`${JSON.stringify(report, null, 2)}\n`, checkedIn)
})

test('rejects duplicate case IDs and invalid recorded costs', () => {
  const invalidCases = JSON.parse(fixtures)
  invalidCases.tiers[0].cases[1].id = invalidCases.tiers[0].cases[0].id
  assert.throws(() => buildReport(JSON.stringify(invalidCases)), /unique/)

  const invalidCost = JSON.parse(fixtures)
  invalidCost.tiers[1].cases[0].recordedCostMicros = 0.25
  assert.throws(() => buildReport(JSON.stringify(invalidCost), calibration), /non-negative integer/)

  const mismatchedClassifier = JSON.parse(fixtures)
  mismatchedClassifier.tiers[1].cases[0].judgeLabel = 'fail'
  assert.throws(() => buildReport(JSON.stringify(mismatchedClassifier), calibration), /match the recorded rubric/)
})
