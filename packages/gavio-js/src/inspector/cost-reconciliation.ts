/** Attempt-level modeled-cost reconciliation over a bounded Inspector event set. */

import { canonicalJson } from '../canonical-json.js'

type JsonRecord = Record<string, unknown>

interface Attempt {
  [key: string]: unknown
  attemptId: string
  traceId: string
  provider?: unknown
  model?: unknown
  attempt?: unknown
  status: string
  amount: string | null
  currency: string | null
  reason?: unknown
  providerStatus?: unknown
  rateCardId?: unknown
  rateCardDigest?: unknown
  requestedModel?: unknown
  resolutionSource?: unknown
  valuationTime?: unknown
  effectiveFrom?: unknown
  effectiveTo?: unknown
  usage?: unknown
  rateComponents?: unknown
  source?: unknown
  verification?: unknown
}

export function buildCostReconciliationReport(
  events: ReadonlyArray<JsonRecord>,
  taskId: string,
): JsonRecord {
  const traceTasks = new Map<string, string>()
  const taskTraces = new Set<string>()
  const seenEvents = new Map<string, JsonRecord>()
  const conflictingEventIds = new Set<string>()
  const attempts = new Map<string, Attempt>()
  const denied = new Set<string>()
  const cacheHits = new Set<string>()

  for (const event of events) {
    const traceId = stringValue(event['traceId'])
    const type = stringValue(event['type'])
    const data = record(event['data']) ?? {}
    if (!traceId || !type) continue
    const eventId = stringValue(event['eventId']) ?? (traceId + ':' + String(event['seq']) + ':' + type)
    const previousEvent = seenEvents.get(eventId)
    if (previousEvent !== undefined) {
      if (
        canonicalJson(previousEvent) !== canonicalJson(event)
        && ['provider.call.start', 'provider.call.end'].includes(String(previousEvent['type']))
        && ['provider.call.start', 'provider.call.end'].includes(type)
      ) {
        markConflictingDelivery(attempts, previousEvent)
        markConflictingDelivery(attempts, event)
        conflictingEventIds.add(eventId)
      }
      continue
    }
    seenEvents.set(eventId, event)
    if (type === 'trace.start') {
      const assignedTask = stringValue(data['rootRunId']) ?? traceId
      traceTasks.set(traceId, assignedTask)
      if (assignedTask === taskId) taskTraces.add(traceId)
      continue
    }

    const assignedTask = stringValue(data['rootRunId']) ?? traceTasks.get(traceId) ?? traceId
    if (assignedTask !== taskId) continue
    taskTraces.add(traceId)

    if (type === 'provider.call.start') {
      const attemptId = stringValue(data['attemptId']) ?? (traceId + ':' + String(data['attempt'] ?? 1))
      const key = attemptKey(traceId, attemptId)
      const item = attempts.get(key) ?? {
        attemptId, traceId, status: 'pending', amount: null, currency: null,
        reason: 'attempt-dispatched-awaiting-usage',
      }
      item.provider = data['provider'] ?? item.provider
      item.model = data['model'] ?? item.model
      item.attempt = data['attempt'] ?? item.attempt
      attempts.set(key, item)
    } else if (type === 'provider.call.end') {
      const attemptId = stringValue(data['attemptId']) ?? (traceId + ':' + String(data['attempt'] ?? 1))
      const key = attemptKey(traceId, attemptId)
      const item = attempts.get(key) ?? {
        attemptId, traceId, status: 'pending', amount: null, currency: null,
        reason: 'attempt-end-without-start',
      }
      const assessment = record(data['gavioCostAssessment'])
      const state = assessmentState(assessment)
      item.providerStatus = data['status']
      if (assessment) {
        item.model = assessment['model'] ?? item.model
        item.rateCardId = assessment['rateCardId']
        for (const key of ['rateCardDigest', 'requestedModel', 'resolutionSource', 'valuationTime', 'effectiveFrom', 'effectiveTo', 'usage', 'rateComponents']) {
          if (Object.hasOwn(assessment, key)) item[key] = assessment[key]
        }
        item.source = assessment['source']
        item.verification = assessment['verification']
      }
      applyAssessment(item, state)
      attempts.set(key, item)
    } else if (type === 'trace.end') {
      if (data['status'] === 'blocked') denied.add(traceId)
      if (data['cacheHit'] === true) cacheHits.add(traceId)
    }
  }

  const totals = new Map<string, bigint>()
  const retryCounts = new Map<string, number>()
  let unknown = 0
  let conflicts = 0
  for (const item of attempts.values()) {
    retryCounts.set(item.traceId, (retryCounts.get(item.traceId) ?? 0) + 1)
    if (item.status === 'priced' || item.status === 'free') {
      const currency = item.currency ?? 'USD'
      totals.set(currency, (totals.get(currency) ?? 0n) + decimalUnits(item.amount ?? '0'))
    } else if (item.status === 'conflict') conflicts += 1
    else unknown += 1
  }
  const byCurrency: Record<string, string> = {}
  for (const [currency, value] of [...totals.entries()].sort(([a], [b]) => a.localeCompare(b))) {
    byCurrency[currency] = formatUnits(value)
  }
  const retries = [...retryCounts.values()].reduce((sum, count) => sum + Math.max(0, count - 1), 0)
  const partial = unknown > 0 || conflicts > 0
  const orderedAttempts = [...attempts.values()].sort((a, b) =>
    a.attemptId.localeCompare(b.attemptId) || a.traceId.localeCompare(b.traceId))
  const attemptedTraces = new Set(orderedAttempts.map((attempt) => attempt.traceId))
  return {
    schemaVersion: 'gavio.cost-reconciliation.v1',
    evidenceScope: 'supplied-event-window',
    taskId,
    coverage: partial ? 'partial' : 'complete',
    requestCount: taskTraces.size,
    providerAttempts: attempts.size,
    retries,
    deniedBeforeDispatch: [...denied].filter((traceId) => !attemptedTraces.has(traceId)).length,
    localCacheHits: cacheHits.size,
    knownModeledSubtotalByCurrency: byCurrency,
    knownModeledSubtotalUsd: byCurrency['USD'] ?? null,
    unknownDispatchedAttempts: unknown,
    conflictingAttempts: conflicts,
    independentBillStatus: 'unavailable',
    taskCorrectness: 'ungraded',
    attempts: orderedAttempts,
    nextAction: partial
      ? 'Resolve every unknown or conflicting dispatched attempt before treating the modeled subtotal as complete.'
      : 'Modeled usage is covered. An independent provider bill is still unavailable.',
  }
}

function markConflictingDelivery(attempts: Map<string, Attempt>, event: JsonRecord): void {
  const traceId = stringValue(event['traceId'])
  const data = record(event['data']) ?? {}
  if (!traceId) return
  const attemptId = stringValue(data['attemptId']) ?? (traceId + ':' + String(data['attempt'] ?? 1))
  const item = attempts.get(attemptKey(traceId, attemptId))
  if (!item) return
  item.status = 'conflict'
  item.amount = null
  item.reason = 'conflicting-event-id-payload'
}

function attemptKey(traceId: string, attemptId: string): string {
  return JSON.stringify([traceId, attemptId])
}

function assessmentState(value: JsonRecord | undefined): {
  status: string; amount: string | null; currency: string | null; reason?: unknown
} {
  if (!value) return { status: 'unknown', amount: null, currency: null, reason: 'usage-assessment-missing' }
  const status = stringValue(value['status'])
  const amount = stringValue(value['amount']) ?? null
  const currency = stringValue(value['currency']) ?? null
  if ((status === 'priced' || status === 'free') && amount !== null && currency !== null) {
    try {
      if (decimalUnits(amount) >= 0n) return { status, amount, currency, reason: value['reason'] }
    } catch { /* malformed values fall through to conflict */ }
    return { status: 'conflict', amount: null, currency, reason: 'invalid-assessment-amount' }
  }
  if (status === 'priced' || status === 'free') {
    return { status: 'conflict', amount: null, currency, reason: 'invalid-assessment-amount' }
  }
  if (status === 'invalid') {
    return { status: 'unknown', amount: null, currency, reason: value['reason'] ?? 'invalid-assessment' }
  }
  return { status: 'unknown', amount: null, currency, reason: value['reason'] ?? 'usage-unavailable' }
}

function applyAssessment(item: Attempt, next: ReturnType<typeof assessmentState>): void {
  if ((item.status === 'priced' || item.status === 'free')
    && (next.status === 'priced' || next.status === 'free')) {
    if (item.amount !== next.amount || item.currency !== next.currency) {
      item.status = 'conflict'
      item.reason = 'conflicting-attempt-assessments'
    }
    return
  }
  if (item.status === 'conflict') return
  if (next.status === 'priced' || next.status === 'free' || (item.status !== 'priced' && item.status !== 'free')) {
    Object.assign(item, next)
  }
}

function decimalUnits(value: string): bigint {
  if (!/^(?:0|[1-9]\d*)\.\d{12}$/.test(value)) throw new Error('invalid decimal amount')
  const [whole, fraction = ''] = value.split('.')
  return BigInt(whole!) * 1_000_000_000_000n + BigInt(fraction.padEnd(12, '0') || '0')
}

function formatUnits(value: bigint): string {
  const whole = value / 1_000_000_000_000n
  const fraction = (value % 1_000_000_000_000n).toString().padStart(12, '0')
  return whole.toString() + '.' + fraction
}

function record(value: unknown): JsonRecord | undefined {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    ? value as JsonRecord
    : undefined
}

function stringValue(value: unknown): string | undefined {
  return typeof value === 'string' ? value : undefined
}
