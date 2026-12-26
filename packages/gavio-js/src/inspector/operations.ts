import { uuid7 } from '../ids.js'

export type AgentOperationKind = 'tool' | 'memory' | 'approval'
export type AgentOperationStatus = 'running' | 'ok' | 'error' | 'blocked' | 'skipped'

export interface AgentOperationStart {
  rootRunId: string
  traceId?: string
  agentId?: string
  sessionId?: string
  kind: AgentOperationKind
  name: string
  toolCallId?: string
  store?: string
}

export interface AgentOperationFinish {
  status: Exclude<AgentOperationStatus, 'running'>
  errorType?: string
  resultCount?: number
  queryTokens?: number
  cacheHit?: boolean
  costUsd?: number
}

export interface AgentOperationRecord {
  schemaVersion: '1.0'
  operationId: string
  rootRunId: string
  traceId?: string
  agentId?: string
  sessionId?: string
  kind: AgentOperationKind
  name: string
  status: AgentOperationStatus
  startedAtUtc: string
  finishedAtUtc?: string
  durationUs?: number
  toolCallId?: string
  store?: string
  resultCount?: number
  queryTokens?: number
  cacheHit?: boolean
  costUsd?: number
  errorType?: string
}

export const DEFAULT_MAX_OPERATIONS_PER_RUN = 100

/** Bounded storage for application-side tool, memory, and approval operations. */
export class AgentOperationBuffer {
  private readonly maxRuns: number
  private readonly maxPerRun: number
  private readonly records = new Map<string, AgentOperationRecord[]>()

  constructor(maxRuns = 1000, maxPerRun = DEFAULT_MAX_OPERATIONS_PER_RUN) {
    if (!Number.isInteger(maxRuns) || maxRuns < 1 || !Number.isInteger(maxPerRun) || maxPerRun < 1) {
      throw new TypeError('operation buffer limits must be positive integers')
    }
    this.maxRuns = maxRuns
    this.maxPerRun = maxPerRun
  }

  begin(record: AgentOperationRecord): void {
    const records = this.records.get(record.rootRunId) ?? []
    this.records.delete(record.rootRunId)
    this.records.set(record.rootRunId, [...records, { ...record }].slice(-this.maxPerRun))
    while (this.records.size > this.maxRuns) {
      const oldest = this.records.keys().next().value as string
      this.records.delete(oldest)
    }
  }

  finish(record: AgentOperationRecord): void {
    const records = this.records.get(record.rootRunId) ?? []
    const index = records.findIndex((item) => item.operationId === record.operationId)
    if (index < 0) {
      this.begin(record)
      return
    }
    const updated = [...records]
    updated[index] = { ...record }
    this.records.delete(record.rootRunId)
    this.records.set(record.rootRunId, updated)
  }

  get(rootRunId: string): AgentOperationRecord[] {
    return (this.records.get(rootRunId) ?? []).map((record) => ({ ...record }))
  }

  rootRunIds(): string[] {
    return [...this.records.keys()].reverse()
  }
}

/** Handle for one application operation. Finishing records only safe metadata. */
export class InspectorOperationSpan {
  private readonly start: AgentOperationRecord
  private readonly startedAt = performance.now()
  private readonly buffer: AgentOperationBuffer
  private finished = false

  constructor(start: AgentOperationStart, buffer: AgentOperationBuffer) {
    if (!start.rootRunId.trim()) throw new TypeError('rootRunId must not be empty')
    if (!start.name.trim()) throw new TypeError('operation name must not be empty')
    if (!['tool', 'memory', 'approval'].includes(start.kind)) {
      throw new TypeError('operation kind must be tool, memory, or approval')
    }
    for (const [field, value] of [
      ['traceId', start.traceId],
      ['agentId', start.agentId],
      ['sessionId', start.sessionId],
      ['toolCallId', start.toolCallId],
      ['store', start.store],
    ] as const) {
      if (value !== undefined && (typeof value !== 'string' || value.trim().length === 0)) {
        throw new TypeError(`${field} must be a non-empty string`)
      }
    }
    this.buffer = buffer
    this.start = {
      schemaVersion: '1.0',
      operationId: uuid7(),
      rootRunId: start.rootRunId,
      kind: start.kind,
      name: start.name,
      status: 'running',
      startedAtUtc: new Date().toISOString(),
      ...(start.traceId ? { traceId: start.traceId } : {}),
      ...(start.agentId ? { agentId: start.agentId } : {}),
      ...(start.sessionId ? { sessionId: start.sessionId } : {}),
      ...(start.toolCallId ? { toolCallId: start.toolCallId } : {}),
      ...(start.store ? { store: start.store } : {}),
    }
    this.buffer.begin(this.start)
  }

  finish(result: AgentOperationFinish): AgentOperationRecord {
    if (this.finished) throw new Error('Inspector operation has already finished')
    if (!['ok', 'error', 'blocked', 'skipped'].includes(result.status)) {
      throw new TypeError('operation status must be ok, error, blocked, or skipped')
    }
    for (const [name, value] of [
      ['resultCount', result.resultCount],
      ['queryTokens', result.queryTokens],
    ] as const) {
      if (value !== undefined && (!Number.isInteger(value) || value < 0)) {
        throw new TypeError(`${name} must be a non-negative integer`)
      }
    }
    if (result.costUsd !== undefined && (!Number.isFinite(result.costUsd) || result.costUsd < 0)) {
      throw new TypeError('costUsd must be a finite non-negative number')
    }
    if (result.cacheHit !== undefined && typeof result.cacheHit !== 'boolean') {
      throw new TypeError('cacheHit must be a boolean')
    }
    if (result.errorType !== undefined && (!result.errorType || typeof result.errorType !== 'string')) {
      throw new TypeError('errorType must be a non-empty string')
    }
    const durationUs = Math.max(0, Math.round((performance.now() - this.startedAt) * 1000))
    const record: AgentOperationRecord = {
      ...this.start,
      status: result.status,
      finishedAtUtc: new Date().toISOString(),
      durationUs,
      ...(result.errorType ? { errorType: result.errorType } : {}),
      ...(result.resultCount !== undefined ? { resultCount: result.resultCount } : {}),
      ...(result.queryTokens !== undefined ? { queryTokens: result.queryTokens } : {}),
      ...(result.cacheHit !== undefined ? { cacheHit: result.cacheHit } : {}),
      ...(result.costUsd !== undefined ? { costUsd: result.costUsd } : {}),
    }
    this.finished = true
    this.buffer.finish(record)
    return { ...record }
  }
}
