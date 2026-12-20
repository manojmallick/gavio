/** AuditRecord — the immutable, per-request audit entry. */

import { createHash } from 'node:crypto'
import type { LoopGuardAuditEntry } from '../../context.js'
import { PromptLineage, TokenUsage } from '../../types.js'

export const SCHEMA_VERSION = '1.0'

function sha256(text: string): string {
  return createHash('sha256').update(text, 'utf-8').digest('hex')
}

/** Deterministic JSON with keys sorted at every nesting level. */
function stableStringify(value: unknown): string {
  if (value === null || typeof value !== 'object') return JSON.stringify(value) ?? 'null'
  if (Array.isArray(value)) return `[${value.map(stableStringify).join(',')}]`
  const obj = value as Record<string, unknown>
  const parts = Object.keys(obj)
    .sort()
    .map((k) => `${JSON.stringify(k)}:${stableStringify(obj[k])}`)
  return `{${parts.join(',')}}`
}

/** A tool call the model requested: name and arguments hash only (F-ADP-03). */
export interface AuditToolCall {
  name: string
  /** SHA-256 hex of the canonical JSON of the call's arguments — never the arguments. */
  argumentsHash: string
}

/** MCP governance and redaction outcome; contains no raw arguments or results. */
export interface AuditMcpCall {
  server: string | null
  tool: string
  direction: 'call' | 'result'
  action: 'allow' | 'deny' | 'redact'
  redactedEntityTypes: string[]
}

export interface AuditRecordInit {
  traceId: string
  provider: string
  model: string
  timestampUtc: string
  parentTraceId?: string | null
  agentId?: string | null
  sessionId?: string | null
  subjectId?: string | null
  modelVersion?: string
  promptHash?: string
  responseHash?: string
  tokenUsage?: TokenUsage
  costUsd?: number
  latencyMs?: number
  piiEntityTypes?: string[]
  piiEntityCounts?: Record<string, number>
  interceptorsFired?: string[]
  cacheHit?: boolean
  cacheType?: string | null
  guardrailOutcome?: string | null
  riskScore?: number | null
  lineage?: PromptLineage | null
  toolCalls?: AuditToolCall[]
  mcpCalls?: AuditMcpCall[]
  loopGuard?: LoopGuardAuditEntry | null
  classifierJudge?: Record<string, unknown> | null
  rootRunId?: string | null
  retryCount?: number
  status?: string | null
  errorType?: string | null
  /** Residency decisions contain region metadata only; omitted when no selector was used. */
  dataResidency?: Array<Record<string, unknown>>
  previousHash?: string
  schemaVersion?: string
}

/**
 * One append-only audit entry. Carries metadata only — never raw content.
 *
 * `promptHash` / `responseHash` are SHA-256 digests so the entry is verifiable
 * without storing sensitive text. `previousHash` is reserved for the v0.2.0
 * hash-chain (F-OBS-02); empty in v0.1.0.
 */
export class AuditRecord {
  traceId: string
  provider: string
  model: string
  timestampUtc: string
  parentTraceId: string | null
  agentId: string | null
  sessionId: string | null
  subjectId: string | null
  modelVersion: string
  promptHash: string
  responseHash: string
  tokenUsage: TokenUsage
  costUsd: number
  latencyMs: number
  piiEntityTypes: string[]
  piiEntityCounts: Record<string, number>
  interceptorsFired: string[]
  cacheHit: boolean
  cacheType: string | null
  guardrailOutcome: string | null
  riskScore: number | null
  lineage: PromptLineage | null
  /**
   * Tool calls the model requested (F-ADP-03): name + arguments hash only, never the
   * arguments. Omitted from the JSON when empty, so existing hash chains still verify.
   */
  toolCalls: AuditToolCall[]
  /** Metadata-only MCP allow-list and redaction outcomes; omitted when empty. */
  mcpCalls: AuditMcpCall[]
  /**
   * The loop guard's verdict on this call (F-REL-09): counts only. Omitted from the JSON when
   * null, so existing hash chains still verify.
   */
  loopGuard: LoopGuardAuditEntry | null
  /** Metadata-only classifier verdict; omitted when absent to preserve older chain inputs. */
  classifierJudge: Record<string, unknown> | null
  /** Resolved task identity and call outcome (F-AGT-01); optional for legacy chain inputs. */
  rootRunId: string | null
  retryCount: number
  status: string | null
  errorType: string | null
  dataResidency: Array<Record<string, unknown>>
  previousHash: string
  schemaVersion: string

  constructor(init: AuditRecordInit) {
    this.traceId = init.traceId
    this.provider = init.provider
    this.model = init.model
    this.timestampUtc = init.timestampUtc
    this.parentTraceId = init.parentTraceId ?? null
    this.agentId = init.agentId ?? null
    this.sessionId = init.sessionId ?? null
    this.subjectId = init.subjectId ?? null
    this.modelVersion = init.modelVersion ?? ''
    this.promptHash = init.promptHash ?? ''
    this.responseHash = init.responseHash ?? ''
    this.tokenUsage = init.tokenUsage ?? new TokenUsage()
    this.costUsd = init.costUsd ?? 0.0
    this.latencyMs = init.latencyMs ?? 0
    this.piiEntityTypes = init.piiEntityTypes ?? []
    this.piiEntityCounts = init.piiEntityCounts ?? {}
    this.interceptorsFired = init.interceptorsFired ?? []
    this.cacheHit = init.cacheHit ?? false
    this.cacheType = init.cacheType ?? null
    this.guardrailOutcome = init.guardrailOutcome ?? null
    this.riskScore = init.riskScore ?? null
    this.lineage = init.lineage ?? null
    this.toolCalls = init.toolCalls ?? []
    this.mcpCalls = init.mcpCalls ?? []
    this.loopGuard = init.loopGuard ?? null
    this.classifierJudge = init.classifierJudge ?? null
    this.rootRunId = init.rootRunId ?? null
    this.retryCount = init.retryCount ?? 0
    this.status = init.status ?? null
    this.errorType = init.errorType ?? null
    this.dataResidency = init.dataResidency ?? []
    this.previousHash = init.previousHash ?? ''
    this.schemaVersion = init.schemaVersion ?? SCHEMA_VERSION
  }

  static nowUtc(): string {
    return new Date().toISOString()
  }

  static hashText(text: string): string {
    return sha256(text)
  }

  toJSON(): Record<string, unknown> {
    const json: Record<string, unknown> = {
      traceId: this.traceId,
      parentTraceId: this.parentTraceId,
      agentId: this.agentId,
      sessionId: this.sessionId,
      subjectId: this.subjectId,
      provider: this.provider,
      model: this.model,
      modelVersion: this.modelVersion,
      timestampUtc: this.timestampUtc,
      promptHash: this.promptHash,
      responseHash: this.responseHash,
      tokenUsage: this.tokenUsage.toJSON(),
      costUsd: this.costUsd,
      latencyMs: this.latencyMs,
      piiEntityTypes: this.piiEntityTypes,
      piiEntityCounts: this.piiEntityCounts,
      interceptorsFired: this.interceptorsFired,
      cacheHit: this.cacheHit,
      cacheType: this.cacheType,
      guardrailOutcome: this.guardrailOutcome,
      riskScore: this.riskScore,
      lineage: this.lineage ? this.lineage.toJSON() : null,
      previousHash: this.previousHash,
      schemaVersion: this.schemaVersion,
    }
    if (this.toolCalls.length > 0) {
      json['toolCalls'] = this.toolCalls.map((call) => ({ ...call }))
    }
    if (this.mcpCalls.length > 0) {
      json['mcpCalls'] = this.mcpCalls.map((call) => ({
        ...call,
        redactedEntityTypes: [...call.redactedEntityTypes],
      }))
    }
    if (this.loopGuard !== null) json['loopGuard'] = { ...this.loopGuard }
    if (this.classifierJudge !== null) json['classifierJudge'] = { ...this.classifierJudge }
    if (this.rootRunId !== null) json['rootRunId'] = this.rootRunId
    if (this.retryCount > 0) json['retryCount'] = this.retryCount
    if (this.status !== null) json['status'] = this.status
    if (this.errorType !== null) json['errorType'] = this.errorType
    if (this.dataResidency.length > 0) {
      json['dataResidency'] = this.dataResidency.map((event) => ({ ...event }))
    }
    return json
  }

  /** Stable JSON with recursively sorted keys — used for the v0.2.0 hash chain. */
  toCanonicalJson(): string {
    return stableStringify(this.toJSON())
  }

  /** Hash of this record's content — used to build the v0.2.0 chain. */
  contentHash(): string {
    return sha256(this.toCanonicalJson())
  }
}
