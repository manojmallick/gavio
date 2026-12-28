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

  it('marks conflicting final amounts reported under different event IDs', () => {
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

  it('marks a reused event ID with a conflicting final amount', () => {
    const conflict = {
      eventId: 'r6-a5-late',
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
    const attempts = report['attempts'] as Array<Record<string, unknown>>
    expect(attempts.find((attempt) => attempt['attemptId'] === 'trace-r6:1')?.['reason'])
      .toBe('conflicting-event-id-payload')
  })

  it('marks a reused event ID with a conflicting provider start', () => {
    const report = buildCostReconciliationReport([
      { eventId: 's', traceId: 't', type: 'trace.start', data: { rootRunId: 'task' } },
      { eventId: 'p-start', traceId: 't', type: 'provider.call.start', data: {
        attempt: 1, attemptId: 't:1', provider: 'mock', model: 'dev',
      } },
      { eventId: 'p-start', traceId: 't', type: 'provider.call.start', data: {
        attempt: 2, attemptId: 't:2', provider: 'backup', model: 'dev',
      } },
      { eventId: 'p-end', traceId: 't', type: 'provider.call.end', data: {
        status: 'ok', attempt: 1, attemptId: 't:1', gavioCostAssessment: {
          status: 'priced', model: 'dev', currency: 'USD', amount: '0.001000000000',
        },
      } },
    ], 'task')
    expect(report['conflictingAttempts']).toBe(1)
    expect(report['knownModeledSubtotalByCurrency']).toEqual({})
    const attempts = report['attempts'] as Array<Record<string, unknown>>
    expect(attempts[0]?.['reason']).toBe('conflicting-event-id-payload')
  })

  it('scopes attempt IDs to their trace', () => {
    const events = (['trace-a', 'trace-b'] as const).flatMap((traceId, index) => {
      const amount = index === 0 ? '0.001000000000' : '0.002000000000'
      return [
        { eventId: `${traceId}:start`, traceId, type: 'trace.start', data: { rootRunId: 'task' } },
        { eventId: `${traceId}:call-start`, traceId, type: 'provider.call.start', data: {
          attempt: 1, attemptId: 'shared-attempt-id', provider: 'mock', model: 'dev',
        } },
        { eventId: `${traceId}:call-end`, traceId, type: 'provider.call.end', data: {
          status: 'ok', attempt: 1, attemptId: 'shared-attempt-id', gavioCostAssessment: {
            status: 'priced', model: 'dev', currency: 'USD', amount,
          },
        } },
      ]
    })
    const report = buildCostReconciliationReport(events, 'task')
    expect(report['providerAttempts']).toBe(2)
    expect(report['knownModeledSubtotalUsd']).toBe('0.003000000000')
    const attempts = report['attempts'] as Array<Record<string, unknown>>
    expect(attempts.map((attempt) => attempt['traceId'])).toEqual(['trace-a', 'trace-b'])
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
