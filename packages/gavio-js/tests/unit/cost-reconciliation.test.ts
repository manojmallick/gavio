import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { buildCostReconciliationReport } from '../../src/inspector/cost-reconciliation.js'

const vector = JSON.parse(readFileSync(
  new URL('../../../../test-vectors/cost-governance/task-reconciliation.json', import.meta.url),
  'utf8',
)) as {
  taskId: string
  partialEvents: Array<Record<string, unknown>>
  lateEvents: Array<Record<string, unknown>>
  expectedPartial: Record<string, unknown>
  expectedFinal: Record<string, unknown>
}

function assertFields(actual: Record<string, unknown>, expected: Record<string, unknown>): void {
  for (const [key, value] of Object.entries(expected)) expect(actual[key], key).toEqual(value)
}

describe('shared cost reconciliation vectors', () => {
  it('keeps unresolved dispatched usage visible', () => {
    const report = buildCostReconciliationReport(vector.partialEvents, vector.taskId)
    assertFields(report, vector.expectedPartial)
    const attempts = report['attempts'] as Array<Record<string, unknown>>
    const priced = attempts.find((attempt) => attempt['attemptId'] === 'trace-r1:1')!
    expect(priced['rateCardDigest']).toBe('sha256:0384e41711e35a526abe91c8b472857be6f13eb9b23c400b252bd4c0b4449944')
    expect(priced['requestedModel']).toBe('dev-model')
    expect((priced['rateComponents'] as Array<Record<string, unknown>>)[0]?.['tokens']).toBe(1000)
  })

  it('settles late usage once and ignores replayed event IDs', () => {
    const report = buildCostReconciliationReport(
      [...vector.partialEvents, ...vector.lateEvents, ...vector.lateEvents],
      vector.taskId,
    )
    assertFields(report, vector.expectedFinal)
    expect(report['attempts']).toHaveLength(5)
  })

  it('marks conflicting final amounts instead of silently adding both', () => {
    const conflict = {
      eventId: 'r6-a5-conflict',
      traceId: 'trace-r6',
      type: 'provider.call.end',
      seq: 5,
      data: {
        status: 'ok',
        attempt: 1,
        attemptId: 'trace-r6:1',
        gavioCostAssessment: {
          status: 'priced',
          model: 'dev-model',
          currency: 'USD',
          amount: '0.000281000000',
        },
      },
    }
    const report = buildCostReconciliationReport(
      [...vector.partialEvents, ...vector.lateEvents, conflict],
      vector.taskId,
    )
    expect(report['coverage']).toBe('partial')
    expect(report['conflictingAttempts']).toBe(1)
    expect(report['knownModeledSubtotalUsd']).toBe('0.009460000000')
  })

  it('does not count a trace with a provider attempt as denied before dispatch', () => {
    const report = buildCostReconciliationReport([
      { eventId: 's', traceId: 't', type: 'trace.start', seq: 0, data: { rootRunId: 'task' } },
      { eventId: 'p-start', traceId: 't', type: 'provider.call.start', seq: 1,
        data: { attempt: 1, attemptId: 't:1', provider: 'mock', model: 'dev' } },
      { eventId: 'p-end', traceId: 't', type: 'provider.call.end', seq: 2,
        data: { status: 'ok', attempt: 1, attemptId: 't:1', gavioCostAssessment: {
          status: 'priced', model: 'dev', currency: 'USD', amount: '0.000000000001',
        } } },
      { eventId: 't-end', traceId: 't', type: 'trace.end', seq: 3,
        data: { rootRunId: 'task', status: 'blocked' } },
    ], 'task')
    expect(report['deniedBeforeDispatch']).toBe(0)
    expect(report['evidenceScope']).toBe('supplied-event-window')
  })
})
