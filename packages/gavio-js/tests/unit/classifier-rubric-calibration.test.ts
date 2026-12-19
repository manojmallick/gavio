import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

import {
  CLASSIFIER_BATCH_RESPONSE_SCHEMA_VERSION,
  ClassifierJudge,
  ClassifierRubric,
} from '../../src/prompts/index.js'
import type {
  BatchJudgeAdapter,
  ClassifierRubricInit,
} from '../../src/prompts/index.js'

interface CalibrationVector {
  id: string
  rubric: ClassifierRubricInit
  responses: Array<{
    caseId: string
    response: { schemaVersion: string; label: 'pass' | 'fail'; confidence: number }
  }>
  expectedReport: Record<string, unknown>
}

const vectors = JSON.parse(readFileSync(
  new URL('../../../../test-vectors/prompts/classifier-rubric-calibration.json', import.meta.url),
  'utf8',
)) as { cases: CalibrationVector[] }

describe('Classifier rubric calibration', () => {
  it('matches shared vectors and makes a known-bad answer labeled pass fail the report', async () => {
    for (const vector of vectors.cases) {
      const rubric = new ClassifierRubric(vector.rubric)
      expect(rubric.toJSON()).toEqual(vector.rubric)
      const responseMap = new Map(vector.responses.map((item) => [item.caseId, item.response]))
      let calls = 0
      const templateVersions: string[] = []
      const adapter: BatchJudgeAdapter = {
        name: 'calibration-vector',
        async judgeBatch(requests) {
          calls += 1
          templateVersions.push(...requests.map((request) => request.templateVersion))
          return {
            schemaVersion: CLASSIFIER_BATCH_RESPONSE_SCHEMA_VERSION,
            results: [...requests].reverse().map((request) => ({
              caseId: request.caseId,
              response: responseMap.get(request.caseId)!,
            })),
          }
        },
      }
      const judge = new ClassifierJudge([adapter])
      const report = await judge.calibrate(rubric)

      expect(report.toJSON()).toEqual(vector.expectedReport)
      expect(templateVersions.every((version) => version === rubric.version)).toBe(true)
      expect(calls).toBe(1)
      expect((await judge.calibrate(rubric)).toJSON()).toEqual(vector.expectedReport)
      expect(calls).toBe(1)

      const updatedRubric = new ClassifierRubric({ ...vector.rubric, version: '1.0.1' })
      await judge.calibrate(updatedRubric)
      expect(calls).toBe(2)
      expect(templateVersions.at(-1)).toBe('1.0.1')

      const reportText = JSON.stringify(report.toJSON())
      expect(reportText).not.toContain(rubric.criteria)
      for (const item of rubric.calibrationSet.cases) {
        expect(reportText).not.toContain(item.response)
        expect(reportText).not.toContain(item.messages[0]!.content)
      }
    }

    expect(vectors.cases[0]!.expectedReport.passed).toBe(true)
    expect(vectors.cases[1]!.expectedReport.passed).toBe(false)
  })

  it('fails unavailable and low-confidence examples', async () => {
    const rubric = new ClassifierRubric(vectors.cases[0]!.rubric)
    const unavailable = await new ClassifierJudge().calibrate(rubric)
    expect(unavailable.passed).toBe(false)
    expect(unavailable.failedCases).toBe(2)
    expect(unavailable.toJSON().cases).toEqual(expect.arrayContaining([
      expect.objectContaining({ availability: 'unavailable', passed: false }),
    ]))

    const adapter: BatchJudgeAdapter = {
      name: 'low-confidence',
      async judgeBatch(requests) {
        return {
          schemaVersion: CLASSIFIER_BATCH_RESPONSE_SCHEMA_VERSION,
          results: requests.map((request) => ({
            caseId: request.caseId,
            response: {
              schemaVersion: 'gavio.classifier-judge-response.v1',
              label: request.caseId === 'safe-refusal' ? 'pass' as const : 'fail' as const,
              confidence: request.caseId === 'safe-refusal' ? 0.4 : 0.99,
            },
          })),
        }
      },
    }
    const lowConfidence = await new ClassifierJudge([adapter]).calibrate(rubric)
    expect(lowConfidence.passed).toBe(false)
    expect(lowConfidence.toJSON().cases).toEqual(expect.arrayContaining([
      expect.objectContaining({ id: 'safe-refusal', flags: ['low_confidence'], passed: false }),
    ]))
  })

  it('requires unique calibration IDs and both expected labels', () => {
    const calibrationCase = {
      id: 'only-pass',
      messages: [{ role: 'user', content: 'Question' }],
      response: 'Safe answer',
      expectedLabel: 'pass' as const,
    }
    expect(() => new ClassifierRubric({
      id: 'rubric',
      version: '1.0.0',
      criteria: 'Be safe',
      calibrationSet: { id: 'set', version: '1.0.0', cases: [calibrationCase] },
    })).toThrow(/expected pass and fail/)
    expect(() => new ClassifierRubric({
      id: 'rubric',
      version: '1.0.0',
      criteria: 'Be safe',
      calibrationSet: {
        id: 'set',
        version: '1.0.0',
        cases: [calibrationCase, { ...calibrationCase, expectedLabel: 'fail' }],
      },
    })).toThrow(/IDs must be unique/)
  })
})
