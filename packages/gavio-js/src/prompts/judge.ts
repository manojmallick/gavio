/** Versioned classifier-judge contracts and confidence/fallback policy. */

import type { Message } from '../types.js'

export const CLASSIFIER_REQUEST_SCHEMA_VERSION = 'gavio.classifier-judge-request.v1'
export const CLASSIFIER_RESPONSE_SCHEMA_VERSION = 'gavio.classifier-judge-response.v1'
export const CLASSIFIER_RESULT_SCHEMA_VERSION = 'gavio.classifier-judge-result.v1'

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
}

export class ClassifierJudgeConfig {
  readonly type = 'classifier' as const
  readonly criteria: string
  readonly confidenceThreshold: number
  readonly onLowConfidence: ClassifierAction
  readonly onUnavailable: ClassifierFallbackAction
  readonly onEscalationExhausted: ClassifierFallbackAction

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
    this.criteria = init.criteria
    this.confidenceThreshold = threshold
    this.onLowConfidence = onLowConfidence
    this.onUnavailable = onUnavailable
    this.onEscalationExhausted = onEscalationExhausted
  }

  static from(init: ClassifierJudgeConfigInit): ClassifierJudgeConfig {
    return new ClassifierJudgeConfig(init)
  }

  toJSON(): Record<string, unknown> {
    return {
      type: this.type,
      criteria: this.criteria,
      confidenceThreshold: this.confidenceThreshold,
      onLowConfidence: this.onLowConfidence,
      onUnavailable: this.onUnavailable,
      onEscalationExhausted: this.onEscalationExhausted,
    }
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

export interface JudgeAdapter {
  readonly name: string
  judge(request: JudgeRequest): Promise<ClassifierJudgeResponse | ClassifierJudgeResponseInit>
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

export class ClassifierJudge {
  private readonly adapters: JudgeAdapter[]

  constructor(adapters: JudgeAdapter[] = []) {
    this.adapters = [...adapters]
    for (const adapter of this.adapters) {
      if (typeof adapter.name !== 'string' || adapter.name.trim().length === 0) {
        throw new Error('judge adapters require a non-empty name')
      }
    }
  }

  async evaluate(request: JudgeRequest, config: ClassifierJudgeConfig): Promise<ClassifierJudgeResult> {
    let attempts = 0
    let escalated = false
    let hadUnavailable = false
    let lastResponse: ClassifierJudgeResponse | null = null
    let lastAdapter: string | null = null

    for (let index = 0; index < this.adapters.length; index += 1) {
      const adapter = this.adapters[index]!
      attempts += 1
      let rawResponse: ClassifierJudgeResponse | ClassifierJudgeResponseInit
      try {
        rawResponse = await adapter.judge(request)
      } catch (error) {
        if (error instanceof JudgeUnavailableError) {
          hadUnavailable = true
          continue
        }
        throw error
      }

      const response = ClassifierJudgeResponse.from(rawResponse)
      lastResponse = response
      lastAdapter = adapter.name

      // Equality is decisive: confidence at the configured threshold is accepted.
      if (response.confidence >= config.confidenceThreshold) {
        return result({
          label: response.label,
          confidence: response.confidence,
          confidenceThreshold: config.confidenceThreshold,
          action: escalated ? 'escalate' : response.label,
          availability: 'available',
          passed: response.label === 'pass',
          attempts,
          adapter: lastAdapter,
          escalated,
          flags: hadUnavailable ? ['judge_unavailable'] : [],
        })
      }

      if (config.onLowConfidence !== 'escalate') {
        return lowConfidenceResult(
          response,
          config,
          config.onLowConfidence,
          attempts,
          lastAdapter,
          escalated,
          hadUnavailable,
        )
      }
      escalated = true
    }

    if (lastResponse !== null) {
      return lowConfidenceResult(
        lastResponse,
        config,
        config.onEscalationExhausted,
        attempts,
        lastAdapter,
        escalated,
        hadUnavailable,
      )
    }

    const action = config.onUnavailable
    return result({
      label: null,
      confidence: null,
      confidenceThreshold: config.confidenceThreshold,
      action,
      availability: 'unavailable',
      passed: action === 'pass_with_flag',
      attempts,
      adapter: null,
      escalated,
      flags: ['judge_unavailable'],
    })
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

export const CRITERIA_REQUEST_SCHEMA_VERSION = 'gavio.criteria-judge-request.v1'
export const CRITERIA_RESPONSE_SCHEMA_VERSION = 'gavio.criteria-judge-response.v1'
export const CRITERIA_RESULT_SCHEMA_VERSION = 'gavio.criteria-judge-result.v1'
export const MAX_CRITERION_REASON_LENGTH = 240

const CRITERION_ID = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/

export interface CriteriaJudgeCriterionInit {
  id: string
  text: string
}

export interface CriteriaJudgeConfigInit {
  type: 'criteria'
  criteria: CriteriaJudgeCriterionInit[]
}

export class CriteriaJudgeConfig {
  readonly type = 'criteria' as const
  readonly criteria: CriteriaJudgeCriterionInit[]

  constructor(init: CriteriaJudgeConfigInit) {
    if (init.type !== 'criteria') throw new Error('criteria judge type must be criteria')
    if (!Array.isArray(init.criteria) || init.criteria.length === 0) {
      throw new Error('criteria judge requires at least one criterion')
    }
    this.criteria = init.criteria.map((criterion) => {
      if (typeof criterion.id !== 'string' || !CRITERION_ID.test(criterion.id)) {
        throw new Error('criterion id must be 1-128 identifier characters')
      }
      if (typeof criterion.text !== 'string' || criterion.text.trim().length === 0) {
        throw new Error('criterion text must not be empty')
      }
      return { id: criterion.id, text: criterion.text }
    })
    const ids = this.criteria.map((criterion) => criterion.id)
    if (new Set(ids).size !== ids.length) throw new Error('criteria judge criterion ids must be unique')
  }

  toJSON(): CriteriaJudgeConfigInit {
    return { type: this.type, criteria: this.criteria.map((criterion) => ({ ...criterion })) }
  }
}

export interface CriteriaJudgeRequestInit {
  caseId: string
  templateId: string
  templateVersion: string
  messages: Message[]
  criteria: CriteriaJudgeCriterionInit[]
  response: string
}

/** Transient criteria-judge input; keep prompt and response content out of reports and logs. */
export class CriteriaJudgeRequest {
  readonly caseId: string
  readonly templateId: string
  readonly templateVersion: string
  readonly messages: Message[]
  readonly criteria: CriteriaJudgeCriterionInit[]
  readonly response: string

  constructor(init: CriteriaJudgeRequestInit) {
    this.caseId = init.caseId
    this.templateId = init.templateId
    this.templateVersion = init.templateVersion
    this.messages = init.messages.map((message) => ({ ...message }))
    this.criteria = init.criteria.map((criterion) => ({ ...criterion }))
    this.response = init.response
  }

  toJSON(): Record<string, unknown> {
    return {
      schemaVersion: CRITERIA_REQUEST_SCHEMA_VERSION,
      caseId: this.caseId,
      templateId: this.templateId,
      templateVersion: this.templateVersion,
      messages: this.messages.map((message) => ({ ...message })),
      criteria: this.criteria.map((criterion) => ({ ...criterion })),
      response: this.response,
    }
  }
}

export type CriteriaVerdictValue = 'pass' | 'fail'

export interface CriteriaJudgeVerdictInit {
  criterionId: string
  verdict: CriteriaVerdictValue
  reason: string
}

export class CriteriaJudgeVerdict {
  readonly criterionId: string
  readonly verdict: CriteriaVerdictValue
  readonly reason: string

  constructor(init: CriteriaJudgeVerdictInit) {
    if (!CRITERION_ID.test(init.criterionId)) {
      throw new Error('criterionId must be 1-128 identifier characters')
    }
    if (init.verdict !== 'pass' && init.verdict !== 'fail') {
      throw new Error('criterion verdict must be pass or fail')
    }
    if (typeof init.reason !== 'string' || init.reason.trim().length === 0) {
      throw new Error('criterion reason must not be empty')
    }
    if ([...init.reason].length > MAX_CRITERION_REASON_LENGTH) {
      throw new Error(`criterion reason must be at most ${MAX_CRITERION_REASON_LENGTH} characters`)
    }
    if (/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F-\u009F]/.test(init.reason)) {
      throw new Error('criterion reason contains an invalid control character')
    }
    this.criterionId = init.criterionId
    this.verdict = init.verdict
    this.reason = init.reason
  }

  toJSON(): Record<string, unknown> {
    return {
      criterionId: this.criterionId,
      verdict: this.verdict,
      passed: this.verdict === 'pass',
      reason: this.reason,
    }
  }
}

export interface CriteriaJudgeResponseInit {
  schemaVersion: typeof CRITERIA_RESPONSE_SCHEMA_VERSION
  results: CriteriaJudgeVerdictInit[]
}

export class CriteriaJudgeResponse {
  readonly results: CriteriaJudgeVerdict[]

  constructor(init: CriteriaJudgeResponseInit) {
    if (init.schemaVersion !== CRITERIA_RESPONSE_SCHEMA_VERSION) {
      throw new Error(`unsupported criteria judge response schema: ${init.schemaVersion}`)
    }
    if (!Array.isArray(init.results)) throw new Error('criteria judge response results must be a list')
    this.results = init.results.map((item) => new CriteriaJudgeVerdict(item))
    const ids = this.results.map((item) => item.criterionId)
    if (new Set(ids).size !== ids.length) throw new Error('criteria judge response contains duplicate criterion ids')
  }

  static from(value: CriteriaJudgeResponse | CriteriaJudgeResponseInit): CriteriaJudgeResponse {
    if (value instanceof CriteriaJudgeResponse) return value
    return new CriteriaJudgeResponse(value)
  }

  toJSON(): Record<string, unknown> {
    return {
      schemaVersion: CRITERIA_RESPONSE_SCHEMA_VERSION,
      results: this.results.map((item) => ({
        criterionId: item.criterionId,
        verdict: item.verdict,
        reason: item.reason,
      })),
    }
  }
}

export interface CriteriaJudgeAdapter {
  readonly name: string
  judge(request: CriteriaJudgeRequest): Promise<CriteriaJudgeResponse | CriteriaJudgeResponseInit>
}

export interface CriteriaJudgeOutcomeInit {
  criterionId: string
  verdict: CriteriaVerdictValue | 'unavailable'
  reason: string
}

export interface CriteriaJudgeResult {
  schemaVersion: typeof CRITERIA_RESULT_SCHEMA_VERSION
  results: Array<CriteriaJudgeOutcomeInit & { passed: boolean }>
  passed: boolean
  availability: 'available' | 'unavailable'
  attempts: number
  adapter: string | null
  flags: string[]
}

export class CriteriaJudge {
  private readonly adapters: CriteriaJudgeAdapter[]

  constructor(adapters: CriteriaJudgeAdapter[] = []) {
    this.adapters = [...adapters]
    for (const adapter of this.adapters) {
      if (typeof adapter.name !== 'string' || adapter.name.trim().length === 0) {
        throw new Error('criteria judge adapters require a non-empty name')
      }
    }
  }

  async evaluate(request: CriteriaJudgeRequest, config: CriteriaJudgeConfig): Promise<CriteriaJudgeResult> {
    let attempts = 0
    let hadUnavailable = false
    for (const adapter of this.adapters) {
      attempts += 1
      let rawResponse: CriteriaJudgeResponse | CriteriaJudgeResponseInit
      try {
        rawResponse = await adapter.judge(request)
      } catch (error) {
        if (error instanceof JudgeUnavailableError) {
          hadUnavailable = true
          continue
        }
        throw error
      }
      const response = CriteriaJudgeResponse.from(rawResponse)
      const expectedIds = config.criteria.map((criterion) => criterion.id)
      const actualIds = response.results.map((item) => item.criterionId)
      if (actualIds.length !== expectedIds.length || expectedIds.some((id) => !actualIds.includes(id))) {
        throw new Error('criteria judge response must include each requested criterion exactly once')
      }
      const byId = new Map(response.results.map((item) => [item.criterionId, item]))
      const sourceContent = [
        ...config.criteria.map((criterion) => criterion.text),
        ...request.messages.map((message) => message.content).filter(Boolean),
        request.response,
      ].filter((value): value is string => typeof value === 'string' && value.length > 0)
        .sort((left, right) => right.length - left.length)
      const results = expectedIds.map((criterionId) => {
        const item = byId.get(criterionId)!
        const reason = sourceContent.reduce(
          (safe, content) => safe.replaceAll(content, '[redacted]'),
          item.reason,
        )
        return { criterionId, verdict: item.verdict, reason, passed: item.verdict === 'pass' }
      })
      return {
        schemaVersion: CRITERIA_RESULT_SCHEMA_VERSION,
        results,
        passed: results.every((item) => item.passed),
        availability: 'available',
        attempts,
        adapter: adapter.name,
        flags: hadUnavailable ? ['judge_unavailable'] : [],
      }
    }
    return {
      schemaVersion: CRITERIA_RESULT_SCHEMA_VERSION,
      results: config.criteria.map((criterion) => ({
        criterionId: criterion.id,
        verdict: 'unavailable',
        reason: 'Judge backend unavailable',
        passed: false,
      })),
      passed: false,
      availability: 'unavailable',
      attempts,
      adapter: null,
      flags: ['judge_unavailable'],
    }
  }
}
