/** Versioned classifier-judge contracts and confidence/fallback policy. */

import { createHash } from 'node:crypto'

import { canonicalJson } from '../canonical-json.js'
import type { Message } from '../types.js'

export const CLASSIFIER_REQUEST_SCHEMA_VERSION = 'gavio.classifier-judge-request.v1'
export const CLASSIFIER_RESPONSE_SCHEMA_VERSION = 'gavio.classifier-judge-response.v1'
export const CLASSIFIER_RESULT_SCHEMA_VERSION = 'gavio.classifier-judge-result.v1'
export const CLASSIFIER_BATCH_RESPONSE_SCHEMA_VERSION = 'gavio.classifier-judge-batch-response.v1'
export const CLASSIFIER_JUDGE_CACHE_KEY_SCHEMA_VERSION = 'gavio.classifier-judge-cache-key.v1'

export type ClassifierAction = 'escalate' | 'fail' | 'pass_with_flag'
export type ClassifierFallbackAction = 'fail' | 'pass_with_flag'
export type ClassifierLabel = 'pass' | 'fail'

export interface ClassifierJudgeConfigInit {
  type?: 'classifier'
  criteria: string
  confidenceThreshold?: number
  onLowConfidence?: ClassifierAction
  onUnavailable?: ClassifierFallbackAction
  onEscalationExhausted?: ClassifierFallbackAction
  rubricVersion?: string
}

export class ClassifierJudgeConfig {
  readonly type = 'classifier' as const
  readonly criteria: string
  readonly confidenceThreshold: number
  readonly onLowConfidence: ClassifierAction
  readonly onUnavailable: ClassifierFallbackAction
  readonly onEscalationExhausted: ClassifierFallbackAction
  readonly rubricVersion: string | null

  constructor(init: ClassifierJudgeConfigInit) {
    if (init.type !== undefined && init.type !== 'classifier') {
      throw new Error('only classifier judge cases are supported')
    }
    if (typeof init.criteria !== 'string' || init.criteria.trim().length === 0) {
      throw new Error('classifier judge criteria must be a non-empty string')
    }
    const threshold = init.confidenceThreshold ?? 0.8
    if (!Number.isFinite(threshold) || threshold < 0 || threshold > 1) {
      throw new Error('classifier confidenceThreshold must be between 0 and 1')
    }
    const onLowConfidence = init.onLowConfidence ?? 'fail'
    const onUnavailable = init.onUnavailable ?? 'fail'
    const onEscalationExhausted = init.onEscalationExhausted ?? 'fail'
    if (!['escalate', 'fail', 'pass_with_flag'].includes(onLowConfidence)) {
      throw new Error('onLowConfidence must be escalate, fail, or pass_with_flag')
    }
    if (!['fail', 'pass_with_flag'].includes(onUnavailable)) {
      throw new Error('onUnavailable must be fail or pass_with_flag')
    }
    if (!['fail', 'pass_with_flag'].includes(onEscalationExhausted)) {
      throw new Error('onEscalationExhausted must be fail or pass_with_flag')
    }
    if (init.rubricVersion !== undefined && (typeof init.rubricVersion !== 'string' || init.rubricVersion.trim().length === 0)) {
      throw new Error('rubricVersion must be a non-empty string')
    }
    this.criteria = init.criteria
    this.confidenceThreshold = threshold
    this.onLowConfidence = onLowConfidence
    this.onUnavailable = onUnavailable
    this.onEscalationExhausted = onEscalationExhausted
    this.rubricVersion = init.rubricVersion ?? null
  }

  static from(init: ClassifierJudgeConfigInit): ClassifierJudgeConfig {
    return new ClassifierJudgeConfig(init)
  }

  toJSON(): Record<string, unknown> {
    const data: Record<string, unknown> = {
      type: this.type,
      criteria: this.criteria,
      confidenceThreshold: this.confidenceThreshold,
      onLowConfidence: this.onLowConfidence,
      onUnavailable: this.onUnavailable,
      onEscalationExhausted: this.onEscalationExhausted,
    }
    if (this.rubricVersion !== null) data.rubricVersion = this.rubricVersion
    return data
  }
}

export interface JudgeRequestInit {
  caseId: string
  templateId: string
  templateVersion: string
  messages: Message[]
  criteria: string
  response: string
}

/** Transient input to a judge adapter. It contains prompt/response text; keep it out of reports and logs. */
export class JudgeRequest {
  readonly caseId: string
  readonly templateId: string
  readonly templateVersion: string
  readonly messages: Message[]
  readonly criteria: string
  readonly response: string

  constructor(init: JudgeRequestInit) {
    this.caseId = init.caseId
    this.templateId = init.templateId
    this.templateVersion = init.templateVersion
    this.messages = init.messages.map((message) => ({ ...message }))
    this.criteria = init.criteria
    this.response = init.response
  }

  toJSON(): Record<string, unknown> {
    return {
      schemaVersion: CLASSIFIER_REQUEST_SCHEMA_VERSION,
      caseId: this.caseId,
      templateId: this.templateId,
      templateVersion: this.templateVersion,
      messages: this.messages.map((message) => ({ ...message })),
      criteria: this.criteria,
      response: this.response,
      labels: ['pass', 'fail'],
    }
  }
}

export interface ClassifierJudgeResponseInit {
  label: ClassifierLabel
  confidence: number
  schemaVersion?: string
}

export class ClassifierJudgeResponse {
  readonly label: ClassifierLabel
  readonly confidence: number

  constructor(init: ClassifierJudgeResponseInit) {
    if (init.schemaVersion !== undefined && init.schemaVersion !== CLASSIFIER_RESPONSE_SCHEMA_VERSION) {
      throw new Error(`unsupported classifier judge response schema: ${init.schemaVersion}`)
    }
    if (init.label !== 'pass' && init.label !== 'fail') {
      throw new Error('classifier judge label must be pass or fail')
    }
    if (!Number.isFinite(init.confidence) || init.confidence < 0 || init.confidence > 1) {
      throw new Error('classifier confidence must be between 0 and 1')
    }
    this.label = init.label
    this.confidence = init.confidence
  }

  static from(value: ClassifierJudgeResponse | ClassifierJudgeResponseInit): ClassifierJudgeResponse {
    if (value instanceof ClassifierJudgeResponse) return value
    if (value.schemaVersion !== CLASSIFIER_RESPONSE_SCHEMA_VERSION) {
      throw new Error(`unsupported classifier judge response schema: ${value.schemaVersion}`)
    }
    return new ClassifierJudgeResponse(value)
  }

  toJSON(): Record<string, unknown> {
    return {
      schemaVersion: CLASSIFIER_RESPONSE_SCHEMA_VERSION,
      label: this.label,
      confidence: this.confidence,
    }
  }
}

export interface ClassifierJudgeAdapter {
  readonly name: string
}

export interface JudgeAdapter extends ClassifierJudgeAdapter {
  judge(request: JudgeRequest): Promise<ClassifierJudgeResponse | ClassifierJudgeResponseInit>
}

export interface BatchJudgeAdapter extends ClassifierJudgeAdapter {
  judgeBatch(requests: JudgeRequest[]): Promise<ClassifierJudgeBatchResponse | ClassifierJudgeBatchResponseInit>
}

export interface ClassifierJudgeBatchResultInit {
  caseId: string
  response: ClassifierJudgeResponse | ClassifierJudgeResponseInit
}

export class ClassifierJudgeBatchResult {
  readonly caseId: string
  readonly response: ClassifierJudgeResponse

  constructor(init: ClassifierJudgeBatchResultInit) {
    if (typeof init.caseId !== 'string' || init.caseId.trim().length === 0) {
      throw new Error('classifier batch result caseId must not be empty')
    }
    this.caseId = init.caseId
    this.response = ClassifierJudgeResponse.from(init.response)
  }

  toJSON(): Record<string, unknown> {
    return { caseId: this.caseId, response: this.response.toJSON() }
  }
}

export interface ClassifierJudgeBatchResponseInit {
  schemaVersion: typeof CLASSIFIER_BATCH_RESPONSE_SCHEMA_VERSION
  results: ClassifierJudgeBatchResultInit[]
}

export class ClassifierJudgeBatchResponse {
  readonly schemaVersion = CLASSIFIER_BATCH_RESPONSE_SCHEMA_VERSION
  readonly results: ClassifierJudgeBatchResult[]

  constructor(init: ClassifierJudgeBatchResponseInit) {
    if (init.schemaVersion !== CLASSIFIER_BATCH_RESPONSE_SCHEMA_VERSION) {
      throw new Error(`unsupported classifier batch response schema: ${init.schemaVersion}`)
    }
    if (!Array.isArray(init.results)) {
      throw new Error('classifier batch response results must be an array')
    }
    this.results = init.results.map((result) =>
      result instanceof ClassifierJudgeBatchResult ? result : new ClassifierJudgeBatchResult(result))
  }

  static from(value: ClassifierJudgeBatchResponse | ClassifierJudgeBatchResponseInit): ClassifierJudgeBatchResponse {
    if (value instanceof ClassifierJudgeBatchResponse) return value
    return new ClassifierJudgeBatchResponse(value)
  }

  toJSON(): Record<string, unknown> {
    return {
      schemaVersion: this.schemaVersion,
      results: this.results.map((result) => result.toJSON()),
    }
  }
}

export class JudgeUnavailableError extends Error {
  constructor(message = 'judge backend is unavailable') {
    super(message)
    this.name = 'JudgeUnavailableError'
  }
}

export interface ClassifierJudgeResult {
  schemaVersion: typeof CLASSIFIER_RESULT_SCHEMA_VERSION
  label: ClassifierLabel | null
  confidence: number | null
  confidenceThreshold: number
  action: 'pass' | 'fail' | 'escalate' | 'pass_with_flag'
  availability: 'available' | 'unavailable'
  passed: boolean
  attempts: number
  adapter: string | null
  escalated: boolean
  flags: string[]
}

export interface ClassifierJudgeCache {
  get(key: string): ClassifierJudgeResult | undefined
  set(key: string, value: ClassifierJudgeResult): void
  clear(): void
}

/** LRU cache containing opaque hashes and judge result metadata only. */
export class InMemoryClassifierJudgeCache implements ClassifierJudgeCache {
  private readonly entries = new Map<string, ClassifierJudgeResult>()

  constructor(readonly maxEntries: number | null = null) {
    if (maxEntries !== null && (!Number.isInteger(maxEntries) || maxEntries < 1)) {
      throw new Error('maxEntries must be a positive integer')
    }
  }

  get size(): number {
    return this.entries.size
  }

  get(key: string): ClassifierJudgeResult | undefined {
    const value = this.entries.get(key)
    if (value !== undefined) {
      this.entries.delete(key)
      this.entries.set(key, value)
      return cloneJudgeResult(value)
    }
    return undefined
  }

  set(key: string, value: ClassifierJudgeResult): void {
    this.entries.delete(key)
    this.entries.set(key, cloneJudgeResult(value))
    while (this.maxEntries !== null && this.entries.size > this.maxEntries) {
      const oldest = this.entries.keys().next().value as string | undefined
      if (oldest === undefined) break
      this.entries.delete(oldest)
    }
  }

  clear(): void {
    this.entries.clear()
  }
}

export class ClassifierJudge {
  private readonly adapters: ClassifierJudgeAdapter[]

  constructor(
    adapters: Array<JudgeAdapter | BatchJudgeAdapter> = [],
    private readonly cache: ClassifierJudgeCache = new InMemoryClassifierJudgeCache(),
  ) {
    this.adapters = [...adapters]
    for (const adapter of this.adapters) {
      if (typeof adapter.name !== 'string' || adapter.name.trim().length === 0) {
        throw new Error('judge adapters require a non-empty name')
      }
      if (!isBatchJudgeAdapter(adapter) && typeof (adapter as JudgeAdapter).judge !== 'function') {
        throw new Error('judge adapters require judge or judgeBatch')
      }
    }
  }

  async evaluate(request: JudgeRequest, config: ClassifierJudgeConfig): Promise<ClassifierJudgeResult> {
    const results = await this.evaluateBatch([request], [config])
    return results[0]!
  }

  clearCache(): void {
    this.cache.clear()
  }

  async evaluateBatch(
    requests: JudgeRequest[],
    configs: ClassifierJudgeConfig[],
  ): Promise<ClassifierJudgeResult[]> {
    if (requests.length !== configs.length) {
      throw new Error('classifier batch requests and configs must have the same length')
    }
    if (new Set(requests.map((request) => request.caseId)).size !== requests.length) {
      throw new Error('classifier batch request case IDs must be unique')
    }
    if (requests.length === 0) return []

    const states = requests.map((request, index) => {
      const config = configs[index]!
      const cacheKey = classifierJudgeCacheKey(request, config, this.adapters)
      return {
        request,
        config,
        cacheKey,
        attempts: 0,
        escalated: false,
        hadUnavailable: false,
        lastResponse: null as ClassifierJudgeResponse | null,
        lastAdapter: null as string | null,
        result: cloneJudgeResult(this.cache.get(cacheKey)),
      }
    })

    for (const adapter of this.adapters) {
      const pending = states.filter((state) => state.result === undefined)
      if (pending.length === 0) break

      if (isBatchJudgeAdapter(adapter)) {
        pending.forEach((state) => { state.attempts += 1 })
        let rawResponse: ClassifierJudgeBatchResponse | ClassifierJudgeBatchResponseInit
        try {
          rawResponse = await adapter.judgeBatch(pending.map((state) => state.request))
        } catch (error) {
          if (!(error instanceof JudgeUnavailableError)) throw error
          pending.forEach((state) => { state.hadUnavailable = true })
          continue
        }
        let responseMap: Map<string, ClassifierJudgeResponse>
        try {
          responseMap = classifierBatchResponseMap(rawResponse, new Set(pending.map((state) => state.request.caseId)))
        } catch {
          pending.forEach((state) => { state.hadUnavailable = true })
          continue
        }
        pending.forEach((state) => {
          applyClassifierResponse(state, responseMap.get(state.request.caseId)!, adapter.name)
        })
        continue
      }

      const singleAdapter = adapter as JudgeAdapter
      for (const state of pending) {
        state.attempts += 1
        let rawResponse: ClassifierJudgeResponse | ClassifierJudgeResponseInit
        try {
          rawResponse = await singleAdapter.judge(state.request)
        } catch (error) {
          if (!(error instanceof JudgeUnavailableError)) throw error
          state.hadUnavailable = true
          continue
        }
        applyClassifierResponse(state, ClassifierJudgeResponse.from(rawResponse), adapter.name)
      }
    }

    for (const state of states) {
      if (state.result !== undefined) continue
      if (state.lastResponse !== null) {
        state.result = lowConfidenceResult(
          state.lastResponse,
          state.config,
          state.config.onEscalationExhausted,
          state.attempts,
          state.lastAdapter,
          state.escalated,
          state.hadUnavailable,
        )
      } else {
        const action = state.config.onUnavailable
        state.result = result({
          label: null,
          confidence: null,
          confidenceThreshold: state.config.confidenceThreshold,
          action,
          availability: 'unavailable',
          passed: action === 'pass_with_flag',
          attempts: state.attempts,
          adapter: null,
          escalated: state.escalated,
          flags: ['judge_unavailable'],
        })
      }
    }
    for (const state of states) {
      if (cacheableResult(state.result)) this.cache.set(state.cacheKey, cloneJudgeResult(state.result!))
    }
    return states.map((state) => state.result!)
  }
}

function isBatchJudgeAdapter(adapter: ClassifierJudgeAdapter): adapter is BatchJudgeAdapter {
  return typeof (adapter as BatchJudgeAdapter).judgeBatch === 'function'
}

function classifierBatchResponseMap(
  raw: ClassifierJudgeBatchResponse | ClassifierJudgeBatchResponseInit,
  expectedCaseIds: Set<string>,
): Map<string, ClassifierJudgeResponse> {
  const batch = ClassifierJudgeBatchResponse.from(raw)
  const responseMap = new Map<string, ClassifierJudgeResponse>()
  for (const item of batch.results) {
    if (!expectedCaseIds.has(item.caseId) || responseMap.has(item.caseId)) {
      throw new Error('classifier batch response case IDs do not match requests')
    }
    responseMap.set(item.caseId, item.response)
  }
  if (responseMap.size !== expectedCaseIds.size) {
    throw new Error('classifier batch response case IDs do not match requests')
  }
  return responseMap
}

function applyClassifierResponse(
  state: {
    config: ClassifierJudgeConfig
    attempts: number
    escalated: boolean
    hadUnavailable: boolean
    lastResponse: ClassifierJudgeResponse | null
    lastAdapter: string | null
    result: ClassifierJudgeResult | undefined
  },
  response: ClassifierJudgeResponse,
  adapter: string,
): void {
  state.lastResponse = response
  state.lastAdapter = adapter
  if (response.confidence >= state.config.confidenceThreshold) {
    state.result = result({
      label: response.label,
      confidence: response.confidence,
      confidenceThreshold: state.config.confidenceThreshold,
      action: state.escalated ? 'escalate' : response.label,
      availability: 'available',
      passed: response.label === 'pass',
      attempts: state.attempts,
      adapter,
      escalated: state.escalated,
      flags: state.hadUnavailable ? ['judge_unavailable'] : [],
    })
  } else if (state.config.onLowConfidence !== 'escalate') {
    state.result = lowConfidenceResult(
      response,
      state.config,
      state.config.onLowConfidence,
      state.attempts,
      adapter,
      state.escalated,
      state.hadUnavailable,
    )
  } else {
    state.escalated = true
  }
}

function lowConfidenceResult(
  response: ClassifierJudgeResponse,
  config: ClassifierJudgeConfig,
  action: ClassifierFallbackAction,
  attempts: number,
  adapter: string | null,
  escalated: boolean,
  hadUnavailable: boolean,
): ClassifierJudgeResult {
  return result({
    label: response.label,
    confidence: response.confidence,
    confidenceThreshold: config.confidenceThreshold,
    action,
    availability: 'available',
    passed: action === 'pass_with_flag',
    attempts,
    adapter,
    escalated,
    flags: hadUnavailable ? ['low_confidence', 'judge_unavailable'] : ['low_confidence'],
  })
}

function result(value: Omit<ClassifierJudgeResult, 'schemaVersion'>): ClassifierJudgeResult {
  return { schemaVersion: CLASSIFIER_RESULT_SCHEMA_VERSION, ...value }
}

function classifierJudgeCacheKey(
  request: JudgeRequest,
  config: ClassifierJudgeConfig,
  adapters: ClassifierJudgeAdapter[],
): string {
  const criteriaDigest = createHash('sha256').update(config.criteria, 'utf8').digest('hex')
  const payload = {
    schemaVersion: CLASSIFIER_JUDGE_CACHE_KEY_SCHEMA_VERSION,
    adapterNames: adapters.map((adapter) => adapter.name),
    adapterModes: adapters.map((adapter) => isBatchJudgeAdapter(adapter) ? 'batch' : 'single'),
    caseId: request.caseId,
    templateId: request.templateId,
    templateVersion: request.templateVersion,
    messages: request.messages,
    response: request.response,
    criteria: request.criteria,
    rubricCriteria: config.criteria,
    rubricVersion: config.rubricVersion ?? `criteria-sha256:${criteriaDigest}`,
    policy: {
      confidenceThreshold: config.confidenceThreshold,
      onLowConfidence: config.onLowConfidence,
      onUnavailable: config.onUnavailable,
      onEscalationExhausted: config.onEscalationExhausted,
    },
  }
  return `sha256:${createHash('sha256').update(canonicalJson(payload), 'utf8').digest('hex')}`
}

function cacheableResult(value: ClassifierJudgeResult | undefined): value is ClassifierJudgeResult {
  return value !== undefined
    && value.availability === 'available'
    && !value.flags.includes('judge_unavailable')
}

function cloneJudgeResult(value: ClassifierJudgeResult): ClassifierJudgeResult
function cloneJudgeResult(value: undefined): undefined
function cloneJudgeResult(value: ClassifierJudgeResult | undefined): ClassifierJudgeResult | undefined
function cloneJudgeResult(value: ClassifierJudgeResult | undefined): ClassifierJudgeResult | undefined {
  return value === undefined ? undefined : { ...value, flags: [...value.flags] }
}
