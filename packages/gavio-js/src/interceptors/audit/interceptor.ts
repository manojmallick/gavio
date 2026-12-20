/** auditInterceptor (F-OBS-01) — captures a full record of every call. */

import type { InterceptorContext } from '../../context.js'
import type { GavioRequest } from '../../request.js'
import type { GavioResponse } from '../../response.js'
import type { PromptLineage } from '../../types.js'
import { newTraceId } from '../../ids.js'
import type { ClassifierJudgeAuditEntry, ClassifierJudgeAuditSink } from '../../prompts/judge.js'
import type { Interceptor } from '../base.js'
import { AuditRecord } from './record.js'
import type { AuditMcpCall } from './record.js'
import type { AuditSink } from './sink.js'
import { stdoutSink } from './sinks/stdout.js'

const PROMPT_HASH_KEY = 'audit_prompt_hash'
const LINEAGE_KEY = 'audit_lineage'
const SUBJECT_ID_KEY = 'audit_subject_id'
const STARTED_KEY = 'audit_started_ms'
const PROVIDER_KEY = 'audit_provider'
const MODEL_KEY = 'audit_model'
const WRITTEN_KEY = 'audit_written'

export const AUDIT_NAME = 'audit'

export interface AuditInterceptorOptions {
  sink?: AuditSink | 'stdout'
  /** F-OBS-02: link each record via previousHash into a tamper-evident chain. */
  hashChain?: boolean
}

/**
 * Build an AuditRecord per request and write it to a sink.
 *
 * Register this as the outermost interceptor so its `after` runs last and sees
 * the final, fully-processed response. It hashes the (already PII-redacted)
 * prompt in `before` and the response in `after` — content is never stored,
 * only digests and metadata.
 */
export class AuditInterceptor implements Interceptor, ClassifierJudgeAuditSink {
  readonly name = AUDIT_NAME
  readonly dryRunSafe = true // auditing is observation-only, so it always runs

  private readonly sink: AuditSink
  private readonly hashChain: boolean
  private lastHash = ''
  private appendQueue: Promise<void> = Promise.resolve()

  constructor(options: AuditInterceptorOptions = {}) {
    this.sink = resolveSink(options.sink)
    this.hashChain = options.hashChain ?? false
  }

  async before(request: GavioRequest, ctx: InterceptorContext): Promise<GavioRequest> {
    ctx.state[PROMPT_HASH_KEY] = AuditRecord.hashText(request.promptText())
    ctx.state[STARTED_KEY] = performance.now()
    ctx.state[PROVIDER_KEY] = request.provider
    ctx.state[MODEL_KEY] = request.model
    if (request.lineage != null) ctx.state[LINEAGE_KEY] = request.lineage
    const subjectId = request.metadata['subject_id']
    if (subjectId != null) ctx.state[SUBJECT_ID_KEY] = String(subjectId)
    return request
  }

  async after(
    response: GavioResponse,
    ctx: InterceptorContext,
  ): Promise<GavioResponse> {
    const record = new AuditRecord({
      traceId: response.traceId,
      parentTraceId: ctx.parentTraceId,
      agentId: ctx.agentId,
      sessionId: ctx.sessionId,
      subjectId: (ctx.state[SUBJECT_ID_KEY] as string | undefined) ?? null,
      timestampUtc: AuditRecord.nowUtc(),
      provider: response.provider,
      model: response.model,
      modelVersion: response.modelVersion,
      promptHash: (ctx.state[PROMPT_HASH_KEY] as string | undefined) ?? '',
      responseHash: AuditRecord.hashText(response.content),
      tokenUsage: response.usage,
      costUsd: response.costUsd,
      latencyMs: response.latencyMs,
      piiEntityTypes: [...ctx.piiEntityTypes],
      piiEntityCounts: { ...ctx.piiEntityCounts },
      interceptorsFired: [...ctx.interceptorsFired],
      cacheHit: response.cacheHit,
      cacheType: response.cacheType,
      guardrailOutcome: ctx.guardrailOutcome,
      riskScore: ctx.riskScore,
      lineage: (ctx.state[LINEAGE_KEY] as PromptLineage | undefined) ?? null,
      toolCalls: response.toolCalls.map((call) => ({
        name: call.name,
        argumentsHash: call.argumentsHash(),
      })),
      mcpCalls: this.mcpGovernanceEvents(ctx),
      loopGuard: ctx.loopGuard !== null ? { ...ctx.loopGuard } : null,
      rootRunId: ctx.rootRunId,
      retryCount: ctx.retryCount,
      status: 'ok',
      dataResidency: residencyEvents(ctx),
    })
    await this.appendRecord(record, false)
    response.audit = record
    ctx.state[WRITTEN_KEY] = true
    return response
  }

  async onError(error: Error, ctx: InterceptorContext): Promise<void> {
    if (ctx.state[WRITTEN_KEY]) return
    const started = ctx.state[STARTED_KEY]
    const latencyMs = typeof started === 'number' ? Math.max(0, Math.round(performance.now() - started)) : 0
    const blocked = ctx.guardrailOutcome === 'FAIL' || ctx.loopGuard?.action === 'stop'
      || ctx.state['data_residency_blocked'] === true || ctx.state['mcp_governance_blocked'] === true
    const record = new AuditRecord({
      traceId: ctx.traceId,
      parentTraceId: ctx.parentTraceId,
      agentId: ctx.agentId,
      sessionId: ctx.sessionId,
      timestampUtc: AuditRecord.nowUtc(),
      provider: String(ctx.state[PROVIDER_KEY] ?? 'unknown'),
      model: String(ctx.state[MODEL_KEY] ?? 'unknown'),
      promptHash: (ctx.state[PROMPT_HASH_KEY] as string | undefined) ?? AuditRecord.hashText(''),
      responseHash: AuditRecord.hashText(''),
      latencyMs,
      interceptorsFired: [...ctx.interceptorsFired],
      guardrailOutcome: ctx.guardrailOutcome,
      loopGuard: ctx.loopGuard !== null ? { ...ctx.loopGuard } : null,
      mcpCalls: this.mcpGovernanceEvents(ctx),
      rootRunId: ctx.rootRunId,
      retryCount: ctx.retryCount,
      status: blocked ? 'blocked' : 'error',
      errorType: error.name || 'Error',
      dataResidency: residencyEvents(ctx),
    })
    await this.appendRecord(record, false)
    ctx.state[WRITTEN_KEY] = true
  }

  private mcpGovernanceEvents(ctx: InterceptorContext): AuditMcpCall[] {
    const raw = ctx.state['mcp_governance_events']
    if (!Array.isArray(raw)) return []
    const out: AuditMcpCall[] = []
    for (const event of raw) {
      if (event === null || typeof event !== 'object') continue
      const value = event as Record<string, unknown>
      const direction = value['direction']
      const action = value['action']
      if (
        (direction !== 'call' && direction !== 'result') ||
        (action !== 'allow' && action !== 'deny' && action !== 'redact')
      ) {
        continue
      }
      out.push({
        server: typeof value['server'] === 'string' ? value['server'] : null,
        tool: typeof value['tool'] === 'string' ? value['tool'] : 'unknown',
        direction,
        action,
        redactedEntityTypes: Array.isArray(value['redactedEntityTypes'])
          ? value['redactedEntityTypes'].filter((item): item is string => typeof item === 'string')
          : [],
      })
    }
    return out
  }

  async recordJudgeVerdict(entry: ClassifierJudgeAuditEntry): Promise<void> {
    if (!this.hashChain) throw new Error('classifier judge audit requires hashChain: true')
    const record = new AuditRecord({
      traceId: newTraceId(),
      provider: 'classifier_judge',
      model: entry.result.adapter ?? 'unknown',
      timestampUtc: AuditRecord.nowUtc(),
      promptHash: entry.promptHash,
      responseHash: entry.responseHash,
      classifierJudge: entry.toJSON(),
    })
    await this.appendRecord(record, true)
  }

  private appendRecord(record: AuditRecord, strict: boolean): Promise<void> {
    const write = this.appendQueue.then(async () => {
      if (this.hashChain) record.previousHash = this.lastHash
      try {
        await this.sink.write(record)
      } catch (error) {
        if (strict) throw error
        // eslint-disable-next-line no-console
        console.error(`[gavio:audit] sink write failed for trace ${record.traceId}`)
        return
      }
      if (this.hashChain) this.lastHash = record.contentHash()
    })
    this.appendQueue = write.catch(() => undefined)
    return write
  }
}

function residencyEvents(ctx: InterceptorContext): Array<Record<string, unknown>> {
  const events = ctx.state['data_residency_events']
  return Array.isArray(events)
    ? events.filter((event): event is Record<string, unknown> =>
        event !== null && typeof event === 'object' && !Array.isArray(event))
      .map((event) => ({ ...event }))
    : []
}

function resolveSink(sink: AuditSink | 'stdout' | undefined): AuditSink {
  if (sink === undefined || sink === 'stdout') return stdoutSink()
  return sink
}

/** Factory: build an audit interceptor. */
export function auditInterceptor(options: AuditInterceptorOptions = {}): AuditInterceptor {
  return new AuditInterceptor(options)
}

/** True if an interceptor is the audit interceptor (used by dev-mode auto-wiring). */
export function isAuditInterceptor(i: Interceptor): boolean {
  return i.name === AUDIT_NAME
}
