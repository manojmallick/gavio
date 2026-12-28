/** Dimension-grouped modeled cost over a supplied runtime-event window. */

import { buildCostReconciliationReport } from './cost-reconciliation.js'
import { canonicalJson } from '../canonical-json.js'

type JsonRecord = Record<string, unknown>
type GroupBy =
  | 'provider' | 'model' | 'agent_id' | 'session_id' | 'feature' | 'tenant' | 'user'
  | 'endpoint' | 'environment' | 'workflow' | 'tool' | 'middleware_chain'

interface TraceInfo {
  taskId: string
  groupValue: string | null
  hasStart: boolean
  hasGroupValue: boolean
  dimensionConflict: boolean
  endStatus: unknown
  endSeen: boolean
  endConflict: boolean
  cacheHit: boolean
}

interface GroupTotals {
  value: string | null
  requests: number
  providerAttempts: number
  retries: number
  deniedBeforeDispatch: number
  localCacheHits: number
  known: Map<string, bigint>
  unknownDispatchedAttempts: number
  conflictingAttempts: number
}

const GROUP_FIELDS: Record<GroupBy, string> = {
  provider: 'provider',
  model: 'model',
  agent_id: 'agentId',
  session_id: 'sessionId',
  feature: 'feature',
  tenant: 'tenant',
  user: 'user',
  endpoint: 'endpoint',
  environment: 'environment',
  workflow: 'workflow',
  tool: 'tool',
  middleware_chain: 'middlewareChain',
}
const COST_DIMENSIONS = new Set(['feature', 'tenant', 'user', 'endpoint', 'environment', 'workflow', 'tool'])
const ATTEMPT_GROUPS = new Set<GroupBy>(['provider', 'model'])

export function buildCostAttributionReport(
  events: ReadonlyArray<JsonRecord>,
  groupBy: string,
): JsonRecord {
  if (!Object.hasOwn(GROUP_FIELDS, groupBy)) {
    throw new Error(`groupBy must be one of ${Object.keys(GROUP_FIELDS).sort().join(', ')}`)
  }
  const dimension = groupBy as GroupBy
  const traceInfo = new Map<string, TraceInfo>()
  const seenEvents = new Map<string, JsonRecord>()
  const conflictingEventIds = new Set<string>()
  const conflictingAttemptKeys = new Set<string>()
  let replayedEventDeliveries = 0
  let malformedDimensionValues = 0

  for (const [index, event] of events.entries()) {
    const eventId = nonEmptyString(event['eventId'])
    const traceId = nonEmptyString(event['traceId'])
    const type = nonEmptyString(event['type'])
    const data = record(event['data'])
    if (!eventId) throw new Error(`runtime event ${index + 1} is missing a stable eventId`)
    if (!traceId) throw new Error(`runtime event ${index + 1} has no traceId`)
    if (event['schemaVersion'] !== '1.0' || !type || !data) {
      throw new Error(`runtime event ${index + 1} has a malformed envelope`)
    }

    let info = traceInfo.get(traceId)
    if (!info) {
      info = {
        taskId: traceId,
        groupValue: null,
        hasStart: false,
        hasGroupValue: false,
        dimensionConflict: false,
        endStatus: null,
        endSeen: false,
        endConflict: false,
        cacheHit: false,
      }
      traceInfo.set(traceId, info)
    }
    const assignedTask = nonEmptyString(data['rootRunId'])
    if (!info.hasStart && assignedTask) info.taskId = assignedTask

    const prior = seenEvents.get(eventId)
    if (prior) {
      if (canonicalJson(prior) === canonicalJson(event)) replayedEventDeliveries += 1
      else {
        conflictingEventIds.add(eventId)
        for (const conflicted of [prior, event]) {
          const ownerTraceId = nonEmptyString(conflicted['traceId'])
          const owner = ownerTraceId ? traceInfo.get(ownerTraceId) : undefined
          const ownerType = conflicted['type']
          const ownerData = record(conflicted['data'])
          if (!ownerTraceId || !owner || !ownerData) continue
          if (ownerType === 'trace.start') owner.dimensionConflict = true
          if (ownerType === 'trace.end') {
            owner.endConflict = true
            owner.endStatus = null
            owner.cacheHit = false
            if (dimension === 'middleware_chain') owner.dimensionConflict = true
          }
          if (ownerType === 'provider.call.start' || ownerType === 'provider.call.end') {
            conflictingAttemptKeys.add(JSON.stringify([ownerTraceId, attemptId(ownerTraceId, ownerData)]))
          }
        }
      }
      continue
    }
    seenEvents.set(eventId, event)

    if (type === 'trace.start') {
      const taskId = nonEmptyString(data['rootRunId']) ?? traceId
      const picked = groupValue(data, dimension)
      if (picked.malformed && dimension !== 'middleware_chain') malformedDimensionValues += 1
      if (!info.hasStart) {
        info.taskId = taskId
        info.hasStart = true
        if (dimension !== 'middleware_chain') {
          info.groupValue = picked.value
          info.hasGroupValue = true
        }
      } else if (info.taskId !== taskId || (dimension !== 'middleware_chain' && info.groupValue !== picked.value)) {
        info.dimensionConflict = true
      }
    } else if (type === 'trace.end') {
      if (dimension === 'middleware_chain') {
        const picked = groupValue(data, dimension)
        if (picked.malformed) malformedDimensionValues += 1
        if (!info.hasGroupValue) {
          info.groupValue = picked.value
          info.hasGroupValue = true
        } else if (info.groupValue !== picked.value) info.dimensionConflict = true
      }
      const cacheHit = data['cacheHit'] === true
      if (!info.endSeen) {
        info.endStatus = data['status']
        info.cacheHit = cacheHit
        info.endSeen = true
      } else if (info.endStatus !== data['status'] || info.cacheHit !== cacheHit) {
        info.endConflict = true
        info.endStatus = null
        info.cacheHit = false
      }
    }
  }

  const taskIds = [...new Set([...traceInfo.values()].map((info) => info.taskId))].sort()
  const attemptsById = new Map<string, JsonRecord>()
  for (const taskId of taskIds) {
    const reconciled = buildCostReconciliationReport(events, taskId)
    const attempts = reconciled['attempts'] as Array<JsonRecord>
    for (const attempt of attempts) {
      const attemptId = nonEmptyString(attempt['attemptId'])
      const traceId = nonEmptyString(attempt['traceId'])
      if (attemptId && traceId) attemptsById.set(JSON.stringify([traceId, attemptId]), attempt)
    }
  }
  let attemptsWithGroupValue = 0
  let attemptsWithoutGroupValue = 0
  for (const [key, attempt] of attemptsById) {
    const traceId = String(attempt['traceId'])
    const info = traceInfo.get(traceId)
    let value: string | null
    if (ATTEMPT_GROUPS.has(dimension)) {
      const rawValue = attempt[dimension]
      if (rawValue === undefined || rawValue === null) value = null
      else if (typeof rawValue === 'string') {
        value = rawValue.trim() || null
        if (!value) malformedDimensionValues += 1
      } else {
        value = null
        malformedDimensionValues += 1
      }
    } else value = info?.groupValue ?? null
    if (info?.dimensionConflict) value = null
    attempt['groupValue'] = value
    if (conflictingAttemptKeys.has(key)) {
      attempt['status'] = 'conflict'
      attempt['amount'] = null
      attempt['reason'] = 'conflicting-event-id-payload'
    }
    if (value === null) attemptsWithoutGroupValue += 1
    else attemptsWithGroupValue += 1
  }
  const attemptsByTrace = new Map<string, JsonRecord[]>()
  for (const attempt of attemptsById.values()) {
    const traceId = nonEmptyString(attempt['traceId'])
    if (!traceId) continue
    const values = attemptsByTrace.get(traceId) ?? []
    values.push(attempt)
    attemptsByTrace.set(traceId, values)
  }

  const groups = new Map<string | null, GroupTotals>()
  const ensureGroup = (value: string | null): GroupTotals => {
    let group = groups.get(value)
    if (!group) {
      group = newGroup(value)
      groups.set(value, group)
    }
    return group
  }
  const totalByCurrency = new Map<string, bigint>()
  const attributedByCurrency = new Map<string, bigint>()
  let unknownDispatchedAttempts = 0
  let conflictingAttempts = 0
  let deniedBeforeDispatch = 0
  let localCacheHits = 0
  let providerAttempts = 0
  let retries = 0
  let requestsWithGroupValue = 0
  let conflictingDimensionAssignments = 0

  for (const [traceId, info] of traceInfo) {
    const traceAttempts = attemptsByTrace.get(traceId) ?? []
    const requestValues = ATTEMPT_GROUPS.has(dimension) && traceAttempts.length
      ? new Set(traceAttempts.map((attempt) => attempt['groupValue'] as string | null))
      : new Set([info.dimensionConflict ? null : info.groupValue])
    const assignedValues = [...requestValues].filter((value): value is string => value !== null)
    if (assignedValues.length) requestsWithGroupValue += 1
    if (info.dimensionConflict) conflictingDimensionAssignments += 1
    const requestGroups = [...requestValues]
    for (const value of requestGroups) {
      ensureGroup(value).requests += 1
    }
    providerAttempts += traceAttempts.length
    retries += Math.max(0, traceAttempts.length - 1)
    const noAttemptValue = info.dimensionConflict ? null : info.groupValue
    const noAttemptGroup = ensureGroup(noAttemptValue)

    if (info.endStatus === 'blocked' && traceAttempts.length === 0 && !info.endConflict) {
      noAttemptGroup.deniedBeforeDispatch += 1
      deniedBeforeDispatch += 1
    }
    if (info.cacheHit && !info.endConflict) {
      noAttemptGroup.localCacheHits += 1
      localCacheHits += 1
    }

    for (const attempt of traceAttempts) {
      const value = attempt['groupValue'] as string | null
      const group = ensureGroup(value)
      group.providerAttempts += 1
      if (ATTEMPT_GROUPS.has(dimension)) {
        const attemptNumber = Number(attempt['attempt'] ?? 1)
        if (Number.isFinite(attemptNumber) && attemptNumber > 1) group.retries += 1
      }
      const status = attempt['status']
      if (status === 'priced' || status === 'free') {
        const currency = nonEmptyString(attempt['currency']) ?? 'USD'
        const amount = decimalUnits(String(attempt['amount']))
        totalByCurrency.set(currency, (totalByCurrency.get(currency) ?? 0n) + amount)
        group.known.set(currency, (group.known.get(currency) ?? 0n) + amount)
        if (value !== null) attributedByCurrency.set(currency, (attributedByCurrency.get(currency) ?? 0n) + amount)
      } else if (status === 'conflict') {
        group.conflictingAttempts += 1
        conflictingAttempts += 1
      } else {
        group.unknownDispatchedAttempts += 1
        unknownDispatchedAttempts += 1
      }
    }
    if (!ATTEMPT_GROUPS.has(dimension) && traceAttempts.length > 1) {
      ensureGroup(noAttemptValue).retries += traceAttempts.length - 1
    }
  }

  const requestsWithoutGroupValue = traceInfo.size - requestsWithGroupValue
  const partial = requestsWithoutGroupValue > 0
    || attemptsWithoutGroupValue > 0
    || malformedDimensionValues > 0
    || conflictingDimensionAssignments > 0
    || conflictingEventIds.size > 0
    || unknownDispatchedAttempts > 0
    || conflictingAttempts > 0
  const orderedGroups = [...groups.values()].sort((left, right) => {
    if (left.value === null) return right.value === null ? 0 : -1
    if (right.value === null) return 1
    return left.value.localeCompare(right.value)
  })
  const totals = formatTotals(totalByCurrency)
  const unassigned = groups.get(null)
  const nextAction = unknownDispatchedAttempts || conflictingAttempts || conflictingEventIds.size
    ? 'Resolve every unknown or conflicting provider attempt before treating known modeled subtotals as complete.'
    : requestsWithoutGroupValue || attemptsWithoutGroupValue || malformedDimensionValues || conflictingDimensionAssignments
      ? 'Supply a valid cost dimension for each request before treating attribution as complete.'
      : 'Modeled usage and attribution are covered for the supplied event window. An independent provider bill is unavailable.'

  return {
    schemaVersion: 'gavio.cost-attribution.v1',
    evidenceScope: 'supplied-event-window',
    inputFormat: 'gavio.runtime-event.v1',
    groupBy: dimension,
    coverage: partial ? 'partial' : 'complete',
    eventCount: events.length,
    uniqueEventCount: seenEvents.size,
    replayedEventDeliveries,
    conflictingEventIds: conflictingEventIds.size,
    requestCount: traceInfo.size,
    requestsWithGroupValue,
    requestsWithoutGroupValue,
    attemptsWithGroupValue,
    attemptsWithoutGroupValue,
    malformedDimensionValues,
    conflictingDimensionAssignments,
    providerAttempts,
    retries,
    deniedBeforeDispatch,
    localCacheHits,
    knownModeledSubtotalByCurrency: totals,
    knownModeledSubtotalUsd: totals['USD'] ?? null,
    attributedKnownSubtotalByCurrency: formatTotals(attributedByCurrency),
    unassignedKnownSubtotalByCurrency: formatTotals(unassigned?.known ?? new Map()),
    unknownDispatchedAttempts,
    conflictingAttempts,
    independentBillStatus: 'unavailable',
    taskCorrectness: 'ungraded',
    groups: orderedGroups.map((group) => ({
      value: group.value,
      requests: group.requests,
      providerAttempts: group.providerAttempts,
      retries: group.retries,
      deniedBeforeDispatch: group.deniedBeforeDispatch,
      localCacheHits: group.localCacheHits,
      knownModeledSubtotalByCurrency: formatTotals(group.known),
      unknownDispatchedAttempts: group.unknownDispatchedAttempts,
      conflictingAttempts: group.conflictingAttempts,
    })),
    attempts: [...attemptsById.values()]
      .sort((left, right) => `${left['traceId']}\u0000${left['attemptId']}`.localeCompare(`${right['traceId']}\u0000${right['attemptId']}`))
      .map((attempt) => {
        const traceId = String(attempt['traceId'])
        return {
          attemptId: attempt['attemptId'],
          traceId,
          groupValue: attempt['groupValue'],
          provider: attempt['provider'] ?? null,
          model: attempt['model'] ?? null,
          status: attempt['status'],
          amount: attempt['amount'] ?? null,
          currency: attempt['currency'] ?? null,
          reason: attempt['reason'] ?? null,
        }
      }),
    nextAction,
  }
}

function groupValue(data: JsonRecord, groupBy: GroupBy): { value: string | null; malformed: boolean } {
  let value: unknown
  if (COST_DIMENSIONS.has(groupBy)) {
    const dimensions = record(data['costDimensions'])
    if (Object.hasOwn(data, 'costDimensions') && !dimensions) return { value: null, malformed: true }
    value = dimensions?.[groupBy]
  } else {
    value = data[GROUP_FIELDS[groupBy]]
    if (groupBy === 'middleware_chain') {
      if (value === undefined || value === null) value = data['interceptorsFired']
      if (Array.isArray(value)) {
        if (value.some((item) => typeof item !== 'string')) return { value: null, malformed: true }
        value = value.length ? value.join('>') : '[]'
      }
    }
  }
  if (value === undefined || value === null) return { value: null, malformed: false }
  if (typeof value !== 'string') return { value: null, malformed: true }
  const trimmed = value.trim()
  return trimmed ? { value: trimmed, malformed: false } : { value: null, malformed: true }
}

function newGroup(value: string | null): GroupTotals {
  return {
    value,
    requests: 0,
    providerAttempts: 0,
    retries: 0,
    deniedBeforeDispatch: 0,
    localCacheHits: 0,
    known: new Map(),
    unknownDispatchedAttempts: 0,
    conflictingAttempts: 0,
  }
}

function decimalUnits(value: string): bigint {
  const match = /^(0|[1-9]\d*)\.(\d{12})$/.exec(value)
  if (!match) throw new Error('cost attribution received an invalid assessment amount')
  return BigInt(match[1]!) * 1_000_000_000_000n + BigInt(match[2]!)
}

function formatTotals(values: Map<string, bigint>): Record<string, string> {
  return Object.fromEntries([...values.entries()].sort(([left], [right]) => left.localeCompare(right)).map(
    ([currency, amount]) => {
      const whole = amount / 1_000_000_000_000n
      const fraction = String(amount % 1_000_000_000_000n).padStart(12, '0')
      return [currency, `${whole}.${fraction}`]
    },
  ))
}

function record(value: unknown): JsonRecord | undefined {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    ? value as JsonRecord
    : undefined
}

function nonEmptyString(value: unknown): string | undefined {
  return typeof value === 'string' && value.trim() ? value : undefined
}

function attemptId(traceId: string, data: JsonRecord): string {
  return nonEmptyString(data['attemptId']) ?? `${traceId}:${data['attempt'] ?? 1}`
}
