#!/usr/bin/env node

/** Deterministic F-EVAL-13 report from checked-in recorded fixtures. */

import { createHash } from 'node:crypto'
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const directory = fileURLToPath(new URL('.', import.meta.url))
const root = resolve(directory, '../..')
const fixturePath = `${directory}fixtures.json`
const calibrationVectorPath = resolve(root, 'test-vectors/prompts/classifier-rubric-calibration.json')
const outputPath = `${directory}latest.json`
const expectedTiers = ['deterministic', 'classifier', 'criteria', 'frontier']

function parseFixtures(raw) {
  const fixtures = JSON.parse(raw)
  if (fixtures.schemaVersion !== 'gavio.eval-judge-evidence-fixtures.v1') {
    throw new Error('unsupported eval judge evidence fixture schema')
  }
  if (!Array.isArray(fixtures.tiers) || fixtures.tiers.length !== expectedTiers.length) {
    throw new Error('fixtures must include exactly the four roadmap judge tiers')
  }
  for (const [index, tier] of fixtures.tiers.entries()) {
    if (tier.tier !== expectedTiers[index] || typeof tier.calibrationSetId !== 'string' || tier.calibrationSetId.length === 0) {
      throw new Error(`unexpected or invalid tier at index ${index}`)
    }
    if (!Array.isArray(tier.cases) || tier.cases.length === 0) {
      throw new Error(`${tier.tier} must include at least one recorded case`)
    }
    const ids = new Set()
    for (const testCase of tier.cases) {
      if (typeof testCase.id !== 'string' || testCase.id.length === 0 || ids.has(testCase.id)) {
        throw new Error(`${tier.tier} case IDs must be non-empty and unique`)
      }
      ids.add(testCase.id)
      if (!['pass', 'fail'].includes(testCase.expectedLabel) || !['pass', 'fail'].includes(testCase.judgeLabel)) {
        throw new Error(`${tier.tier}/${testCase.id} labels must be pass or fail`)
      }
      if (!Number.isSafeInteger(testCase.recordedCostMicros) || testCase.recordedCostMicros < 0) {
        throw new Error(`${tier.tier}/${testCase.id} recordedCostMicros must be a non-negative integer`)
      }
    }
  }
  return fixtures
}

export function buildReport(raw, calibrationRaw = readFileSync(calibrationVectorPath, 'utf8')) {
  const fixtures = parseFixtures(raw)
  const calibrationVector = JSON.parse(calibrationRaw)
  if (calibrationVector.schemaVersion !== 'gavio.classifier-rubric-calibration-vectors.v1') {
    throw new Error('unsupported classifier rubric calibration vector schema')
  }
  const classifierCases = fixtures.tiers.find((tier) => tier.tier === 'classifier').cases
  const recordedCalibrationCases = calibrationVector.cases.flatMap((suite) => {
    const responses = new Map(suite.responses.map((item) => [item.caseId, item.response.label]))
    return suite.rubric.calibrationSet.cases.map((testCase) => ({
      id: `${testCase.id}-${suite.id}`,
      expectedLabel: testCase.expectedLabel,
      judgeLabel: responses.get(testCase.id),
    }))
  })
  if (recordedCalibrationCases.length !== classifierCases.length
    || recordedCalibrationCases.some((source, index) => {
      const fixtureCase = classifierCases[index]
      return fixtureCase.id !== source.id
        || fixtureCase.expectedLabel !== source.expectedLabel
        || fixtureCase.judgeLabel !== source.judgeLabel
    })) {
    throw new Error('classifier tier cases must match the recorded rubric calibration vectors')
  }
  const tiers = fixtures.tiers.map((tier) => {
    const agreementCount = tier.cases.filter((item) => item.expectedLabel === item.judgeLabel).length
    const recordedCostMicros = tier.cases.reduce((total, item) => total + item.recordedCostMicros, 0)
    return {
      tier: tier.tier,
      calibrationSetId: tier.calibrationSetId,
      caseCount: tier.cases.length,
      agreementCount,
      agreementRate: Number((agreementCount / tier.cases.length).toFixed(4)),
      recordedCostUsd: Number((recordedCostMicros / 1_000_000).toFixed(6)),
      costPer1000CasesUsd: Number((recordedCostMicros * 1000 / tier.cases.length / 1_000_000).toFixed(6)),
    }
  })
  return {
    schemaVersion: 'gavio.eval-judge-evidence.v1',
    generatedFrom: 'benchmarks/eval-judge-evidence/fixtures.json',
    recordedOn: fixtures.recordedOn,
    fixtureSha256: createHash('sha256').update(raw).digest('hex'),
    calibrationVectorSha256: createHash('sha256').update(calibrationRaw).digest('hex'),
    fixtureNotice: fixtures.fixtureNotice,
    tiers,
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const raw = readFileSync(fixturePath, 'utf8')
  const calibrationRaw = readFileSync(calibrationVectorPath, 'utf8')
  const report = `${JSON.stringify(buildReport(raw, calibrationRaw), null, 2)}\n`
  if (process.argv.includes('--check')) {
    let current
    try {
      current = readFileSync(outputPath, 'utf8')
    } catch {
      throw new Error('benchmarks/eval-judge-evidence/latest.json is missing; run generate.mjs')
    }
    if (current !== report) {
      throw new Error('eval judge evidence is stale; run node benchmarks/eval-judge-evidence/generate.mjs')
    }
    process.stdout.write('eval judge evidence is current\n')
  } else {
    writeFileSync(outputPath, report)
    process.stdout.write(`${report}`)
  }
}
