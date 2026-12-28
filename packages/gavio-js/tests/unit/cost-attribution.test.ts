import { mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { jsonlRuntimeExporter, type GavioRuntimeEvent } from '../../src/exporters/index.js'
import { buildCostAttributionReport } from '../../src/inspector/cost-attribution.js'

type RecordValue = Record<string, unknown>
const vector = JSON.parse(readFileSync(
  new URL('../../../../test-vectors/cost-governance/cost-attribution.json', import.meta.url),
  'utf8',
)) as {
  groupBy: string
  events: Array<RecordValue>
  expected: RecordValue
}

function event(eventId: string, traceId: string, type: string, seq: number, data: RecordValue): RecordValue {
  return { schemaVersion: '1.0', eventId, traceId, type, tNs: seq + 1, seq, data }
}

function trace(
  traceId: string,
  dimensions: RecordValue | null,
  attempts: Array<{ status?: string; amount: string | null; provider?: string; model?: string }>,
  options: { status?: string; cacheHit?: boolean; wallTime?: string } = {},
): RecordValue[] {
  const startData: RecordValue = {
    rootRunId: traceId,
    provider: 'mock',
    model: 'dev-model',
    agentId: 'demo-agent',
    sessionId: 'demo-session',
    wallTimeUtc: options.wallTime ?? '2026-12-27T00:00:00+00:00',
  }
  if (dimensions !== null) startData['costDimensions'] = dimensions
  const events = [event(`${traceId}:start`, traceId, 'trace.start', 0, startData)]
  let seq = 1
  attempts.forEach((attempt, index) => {
    const attemptNumber = index + 1
    const attemptId = `${traceId}:${attemptNumber}`
    const provider = attempt.provider ?? 'mock'
    const model = attempt.model ?? 'dev-model'
    events.push(event(`${traceId}:attempt:${attemptNumber}:start`, traceId, 'provider.call.start', seq++, {
      provider, model, attempt: attemptNumber, attemptId,
    }))
    const status = attempt.status ?? 'priced'
    const assessment: RecordValue = {
      status,
      model,
      currency: 'USD',
      amount: attempt.amount,
    }
    if (status === 'priced') assessment['amountUsd'] = attempt.amount
    else assessment['reason'] = 'final-provider-usage-unavailable'
    events.push(event(`${traceId}:attempt:${attemptNumber}:end`, traceId, 'provider.call.end', seq++, {
      durationUs: 100,
      status: 'ok',
      attempt: attemptNumber,
      attemptId,
      gavioCostAssessment: assessment,
    }))
  })
  events.push(event(`${traceId}:end`, traceId, 'trace.end', seq, {
    status: options.status ?? 'ok',
    latencyMs: 1,
    interceptorsFired: ['audit'],
    cacheHit: options.cacheHit ?? false,
  }))
  return events
}

describe('runtime-event cost attribution report', () => {
  it('matches the shared attempt-level provider fallback vector', () => {
    const report = buildCostAttributionReport(vector.events, vector.groupBy)
    for (const key of [
      'coverage',
      'requestCount',
      'requestsWithGroupValue',
      'requestsWithoutGroupValue',
      'attemptsWithGroupValue',
      'attemptsWithoutGroupValue',
      'providerAttempts',
      'retries',
      'knownModeledSubtotalByCurrency',
      'attributedKnownSubtotalByCurrency',
      'unassignedKnownSubtotalByCurrency',
    ]) expect(report[key], key).toEqual(vector.expected[key])
    const groups = report['groups'] as Array<RecordValue>
    expect(groups.map((group) => Object.fromEntries([
      'value', 'requests', 'providerAttempts', 'retries', 'knownModeledSubtotalByCurrency',
    ].map((key) => [key, group[key]])))).toEqual(vector.expected['groups'])
    expect(report['attempts']).toEqual(vector.expected['attempts'])
  })

  it('groups known costs by tenant with exact currency totals', () => {
    const report = buildCostAttributionReport([
      ...trace('trace-alpha', { tenant: 'alpha' }, [{ amount: '0.001000000000' }]),
      ...trace('trace-beta', { tenant: 'beta' }, [{ amount: '0.002000000000' }]),
    ], 'tenant')
    expect(report['schemaVersion']).toBe('gavio.cost-attribution.v1')
    expect(report['coverage']).toBe('complete')
    expect(report['knownModeledSubtotalByCurrency']).toEqual({ USD: '0.003000000000' })
    expect(report['attributedKnownSubtotalByCurrency']).toEqual({ USD: '0.003000000000' })
    expect(report['unassignedKnownSubtotalByCurrency']).toEqual({})
    const groups = report['groups'] as Array<RecordValue>
    expect(groups.map((group) => [group['value'], group['knownModeledSubtotalByCurrency']])).toEqual([
      ['alpha', { USD: '0.001000000000' }],
      ['beta', { USD: '0.002000000000' }],
    ])
  })

  it('keeps missing dimensions, unknown prices, and exact replays separate', () => {
    const alpha = trace('trace-alpha', { tenant: 'alpha' }, [{ amount: '0.001000000000' }])
    const beta = trace('trace-beta', { tenant: 'beta' }, [{ amount: '0.002000000000' }])
    const missing = trace('trace-missing', null, [{ amount: '0.003000000000' }])
    const unknown = trace('trace-unknown-price', { tenant: 'alpha' }, [
      { status: 'unknown', amount: null },
    ])
    const replay = structuredClone(beta[2]!)
    const report = buildCostAttributionReport([...alpha, ...beta, ...missing, ...unknown, replay], 'tenant')
    const groups = new Map((report['groups'] as Array<RecordValue>).map((group) => [group['value'], group]))
    expect(report['knownModeledSubtotalByCurrency']).toEqual({ USD: '0.006000000000' })
    expect(report['attributedKnownSubtotalByCurrency']).toEqual({ USD: '0.003000000000' })
    expect(report['unassignedKnownSubtotalByCurrency']).toEqual({ USD: '0.003000000000' })
    expect(report['requestsWithGroupValue']).toBe(3)
    expect(report['requestsWithoutGroupValue']).toBe(1)
    expect(report['unknownDispatchedAttempts']).toBe(1)
    expect(report['replayedEventDeliveries']).toBe(1)
    expect(report['coverage']).toBe('partial')
    expect(groups.get('alpha')?.['unknownDispatchedAttempts']).toBe(1)
    expect(groups.get(null)?.['knownModeledSubtotalByCurrency']).toEqual({ USD: '0.003000000000' })
  })

  it('counts billed retries once and excludes a conflicting event replay', () => {
    const retryEvents = trace('trace-retry', { tenant: 'beta' }, [
      { amount: '0.002000000000' },
      { amount: '0.000500000000' },
    ])
    const retryReport = buildCostAttributionReport([...retryEvents, structuredClone(retryEvents[2]!)], 'tenant')
    expect(retryReport['providerAttempts']).toBe(2)
    expect(retryReport['retries']).toBe(1)
    expect(retryReport['replayedEventDeliveries']).toBe(1)
    expect(retryReport['knownModeledSubtotalUsd']).toBe('0.002500000000')

    const conflict = structuredClone(retryEvents[2]!)
    const data = conflict['data'] as RecordValue
    const assessment = data['gavioCostAssessment'] as RecordValue
    assessment['amount'] = '0.002100000000'
    assessment['amountUsd'] = '0.002100000000'
    const report = buildCostAttributionReport([...retryEvents.slice(0, 3), conflict], 'tenant')
    expect(report['conflictingEventIds']).toBe(1)
    expect(report['conflictingAttempts']).toBe(1)
    expect(report['knownModeledSubtotalByCurrency']).toEqual({})
    expect(report['coverage']).toBe('partial')
    const attempts = report['attempts'] as Array<RecordValue>
    expect(attempts[0]?.['reason']).toBe('conflicting-event-id-payload')
  })

  it('does not collide missing values with a literal unknown tenant', () => {
    const events = [
      ...trace('trace-missing', null, [{ amount: '0.001000000000' }]),
      ...trace('trace-unknown', { tenant: 'unknown' }, [{ amount: '0.002000000000' }]),
      ...trace('trace-malformed', { tenant: 42 }, [{ amount: '0.003000000000' }]),
      ...trace('trace-null', { tenant: null }, [{ amount: '0.004000000000' }]),
      ...trace('trace-blank', { tenant: '  ' }, [{ amount: '0.005000000000' }]),
    ]
    const report = buildCostAttributionReport(events, 'tenant')
    const groups = new Map((report['groups'] as Array<RecordValue>).map((group) => [group['value'], group]))
    expect([...groups.keys()]).toEqual([null, 'unknown'])
    expect(report['requestsWithoutGroupValue']).toBe(4)
    expect(report['malformedDimensionValues']).toBe(2)
    expect(report['knownModeledSubtotalByCurrency']).toEqual({ USD: '0.015000000000' })
    expect(groups.get(null)?.['knownModeledSubtotalByCurrency']).toEqual({ USD: '0.013000000000' })
    expect(groups.get('unknown')?.['knownModeledSubtotalByCurrency']).toEqual({ USD: '0.002000000000' })
  })

  it('groups feature and pseudonymous user dimensions', () => {
    const events = trace('trace-feature-user', {
      tenant: 'alpha', feature: 'support-chat', user: 'user-7f2a',
    }, [{ amount: '0.001000000000' }])
    expect((buildCostAttributionReport(events, 'feature')['groups'] as Array<RecordValue>)[0]?.['value'])
      .toBe('support-chat')
    expect((buildCostAttributionReport(events, 'user')['groups'] as Array<RecordValue>)[0]?.['value'])
      .toBe('user-7f2a')
  })

  it('reads JSONL written by the runtime exporter and preserves the persisted input', () => {
    const directory = mkdtempSync(join(tmpdir(), 'gavio-cost-attribution-'))
    const path = join(directory, 'runtime-events.jsonl')
    try {
      const events = [
        ...trace('trace-alpha', { tenant: 'alpha' }, [{ amount: '0.001000000000' }]),
        ...trace('trace-beta', { tenant: 'beta' }, [{ amount: '0.002000000000' }]),
      ]
      const exporter = jsonlRuntimeExporter({ path })
      for (const item of events) exporter.exportEvent(item as unknown as GavioRuntimeEvent)
      const persisted = readFileSync(path, 'utf8')
      const reopened = persisted.trim().split('\n').map((line) => JSON.parse(line) as RecordValue)
      const report = buildCostAttributionReport(reopened, 'tenant')
      expect(report['knownModeledSubtotalByCurrency']).toEqual({ USD: '0.003000000000' })
      expect(readFileSync(path, 'utf8')).toBe(persisted)
    } finally {
      rmSync(directory, { recursive: true, force: true })
    }
  })

  it('attributes provider and model spend to each dispatched attempt', () => {
    const events = trace('trace-fallback', { tenant: 'alpha' }, [
      { amount: '0.001000000000', provider: 'primary', model: 'large' },
      { amount: '0.002000000000', provider: 'backup', model: 'small' },
    ])
    const byProvider = buildCostAttributionReport(events, 'provider')
    const byModel = buildCostAttributionReport(events, 'model')
    const providers = new Map((byProvider['groups'] as Array<RecordValue>).map((group) => [group['value'], group]))
    const models = new Map((byModel['groups'] as Array<RecordValue>).map((group) => [group['value'], group]))
    expect(providers.get('primary')?.['knownModeledSubtotalByCurrency']).toEqual({ USD: '0.001000000000' })
    expect(providers.get('backup')?.['knownModeledSubtotalByCurrency']).toEqual({ USD: '0.002000000000' })
    expect(providers.get('backup')?.['retries']).toBe(1)
    expect(models.get('large')?.['knownModeledSubtotalByCurrency']).toEqual({ USD: '0.001000000000' })
    expect(models.get('small')?.['knownModeledSubtotalByCurrency']).toEqual({ USD: '0.002000000000' })
    expect(byProvider['requestsWithGroupValue']).toBe(1)
    expect(byProvider['attemptsWithGroupValue']).toBe(2)
    expect(byProvider['attemptsWithoutGroupValue']).toBe(0)
  })

  it('uses trace-end interceptor names for middleware-chain grouping', () => {
    const report = buildCostAttributionReport(
      trace('trace-chain', { tenant: 'alpha' }, [{ amount: '0.001000000000' }]),
      'middleware_chain',
    )
    const groups = report['groups'] as Array<RecordValue>
    expect(groups[0]?.['value']).toBe('audit')
    expect(groups[0]?.['knownModeledSubtotalByCurrency']).toEqual({ USD: '0.001000000000' })
  })

  it('excludes an attempt whose provider-start event ID is reused', () => {
    const events = trace('trace-start-conflict', { tenant: 'alpha' }, [{ amount: '0.001000000000' }])
    const conflict = structuredClone(events[1]!)
    const data = conflict['data'] as RecordValue
    data['attemptId'] = 'different-attempt'
    const report = buildCostAttributionReport([...events.slice(0, 2), conflict, ...events.slice(2)], 'tenant')
    expect(report['conflictingEventIds']).toBe(1)
    expect(report['conflictingAttempts']).toBe(1)
    expect(report['knownModeledSubtotalByCurrency']).toEqual({})
  })

  it('marks a malformed cost-dimension container as partial', () => {
    const events = trace('trace-malformed-container', { tenant: 'alpha' }, [{ amount: '0.001000000000' }])
    const start = events[0]!['data'] as RecordValue
    start['costDimensions'] = 'alpha'
    const report = buildCostAttributionReport(events, 'tenant')
    expect(report['malformedDimensionValues']).toBe(1)
    expect(report['attemptsWithoutGroupValue']).toBe(1)
    expect(report['coverage']).toBe('partial')
  })

  it('keeps pre-dispatch refusals and cache hits separate from provider attempts', () => {
    const events = [
      ...trace('trace-denied', { tenant: 'alpha' }, [], { status: 'blocked' }),
      ...trace('trace-cache', { tenant: 'beta' }, [], { cacheHit: true }),
    ]
    const report = buildCostAttributionReport(events, 'tenant')
    expect(report['providerAttempts']).toBe(0)
    expect(report['deniedBeforeDispatch']).toBe(1)
    expect(report['localCacheHits']).toBe(1)
    const groups = new Map((report['groups'] as Array<RecordValue>).map((group) => [group['value'], group]))
    expect(groups.get('alpha')?.['deniedBeforeDispatch']).toBe(1)
    expect(groups.get('beta')?.['localCacheHits']).toBe(1)
  })

  it('rejects a report dimension outside the documented set', () => {
    expect(() => buildCostAttributionReport([], 'subject_id')).toThrow(/groupBy must be one of/)
  })
})
