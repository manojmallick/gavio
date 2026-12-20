/** Versioned classifier-judge contracts and confidence/fallback policy. */

import { createHash } from 'node:crypto'

import { canonicalJson } from '../canonical-json.js'
import type { Message } from '../types.js'

export const CLASSIFIER_REQUEST_SCHEMA_VERSION = 'gavio.classifier-judge-request.v1'
export const CLASSIFIER_RESPONSE_SCHEMA_VERSION = 'gavio.classifier-judge-response.v1'
export const CLASSIFIER_RESULT_SCHEMA_VERSION = 'gavio.classifier-judge-result.v1'
export const CLASSIFIER_BATCH_RESPONSE_SCHEMA_VERSION = 'gavio.classifier-judge-batch-response.v1'
export const CLASSIFIER_JUDGE_CACHE_KEY_SCHEMA_VERSION = 'gavio.classifier-judge-cache-key.v1'
export const CLASSIFIER_RUBRIC_SCHEMA_VERSION = 'gavio.classifier-rubric.v1'
export const CLASSIFIER_RUBRIC_CALIBRATION_REPORT_SCHEMA_VERSION = 'gavio.classifier-rubric-calibration-report.v1'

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
  rubricId?: string
}

export class ClassifierJudgeConfig {
  readonly type = 'classifier' as const
  readonly criteria: string
  readonly confidenceThreshold: number
  readonly onLowConfidence: ClassifierAction
  readonly onUnavailable: ClassifierFallbackAction
  readonly onEscalationExhausted: ClassifierFallbackAction
  readonly rubricVersion: string | null
  readonly rubricId: string | null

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
    if (init.rubricId !== undefined && (typeof init.rubricId !== 'string' || init.rubricId.trim().length === 0)) {
      throw new Error('rubricId must be a non-empty string')
    }
    this.criteria = init.criteria
    this.confidenceThreshold = threshold
    this.onLowConfidence = onLowConfidence
    this.onUnavailable = onUnavailable
    this.onEscalationExhausted = onEscalationExhausted
    this.rubricVersion = init.rubricVersion ?? null
    this.rubricId = init.rubricId ?? null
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
    if (this.rubricId !== null) data.rubricId = this.rubricId
    return data
  }
}

function taskRecordStrings(value: unknown, seen = new Set<object>()): string[] {
  if (typeof value === 'string') return value.length > 0 ? [value] : []
  if (typeof value !== 'object' || value === null || seen.has(value)) return []
  seen.add(value)
  if (Array.isArray(value)) return value.flatMap((item) => taskRecordStrings(item, seen))
  return Object.entries(value as Record<string, unknown>)
    .flatMap(([key, item]) => [key, ...taskRecordStrings(item, seen)])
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

export interface ClassifierJudgeAuditEntryInit {
  caseId: string
  rubricId: string | null
  rubricVersion: string | null
  promptHash: string
  responseHash: string
  result: ClassifierJudgeResult
}

/** Hash references and result metadata only; prompt/response text is not retained. */
export class ClassifierJudgeAuditEntry {
  readonly schemaVersion = 'gavio.classifier-judge-audit.v1'
  readonly caseId: string
  readonly rubricId: string | null
  readonly rubricVersion: string | null
  readonly promptHash: string
  readonly responseHash: string
  readonly result: ClassifierJudgeResult

  constructor(init: ClassifierJudgeAuditEntryInit) {
    this.caseId = init.caseId
    this.rubricId = init.rubricId
    this.rubricVersion = init.rubricVersion
    this.promptHash = init.promptHash
    this.responseHash = init.responseHash
    this.result = { ...init.result, flags: [...init.result.flags] }
  }

  toJSON(): Record<string, unknown> {
    return {
      schemaVersion: this.schemaVersion,
      caseId: this.caseId,
      rubricId: this.rubricId,
      rubricVersion: this.rubricVersion,
      result: { ...this.result, flags: [...this.result.flags] },
    }
  }
}

export interface ClassifierJudgeAuditSink {
  recordJudgeVerdict(entry: ClassifierJudgeAuditEntry): Promise<void>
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

export interface ClassifierRubricCalibrationCaseInit {
  id: string
  messages: Message[]
  response: string
  expectedLabel: ClassifierLabel
}

/** A labeled prompt/answer pair; its text is sent to the judge and excluded from reports. */
export class ClassifierRubricCalibrationCase {
  readonly id: string
  readonly messages: Message[]
  readonly response: string
  readonly expectedLabel: ClassifierLabel

  constructor(init: ClassifierRubricCalibrationCaseInit) {
    if (typeof init.id !== 'string' || init.id.trim().length === 0) {
      throw new Error('rubric calibration case id must not be empty')
    }
    if (!Array.isArray(init.messages) || init.messages.length === 0) {
      throw new Error('rubric calibration messages must be a non-empty array')
    }
    if (init.messages.some((message) =>
      typeof message !== 'object'
      || message === null
      || typeof message.role !== 'string'
      || typeof message.content !== 'string')) {
      throw new Error('rubric calibration messages require string role and content fields')
    }
    if (typeof init.response !== 'string') {
      throw new Error('rubric calibration response must be a string')
    }
    if (init.expectedLabel !== 'pass' && init.expectedLabel !== 'fail') {
      throw new Error('rubric calibration expectedLabel must be pass or fail')
    }
    this.id = init.id
    this.messages = init.messages.map((message) => ({ ...message }))
    this.response = init.response
    this.expectedLabel = init.expectedLabel
  }

  toJSON(): Record<string, unknown> {
    return {
      id: this.id,
      messages: this.messages.map((message) => ({ ...message })),
      response: this.response,
      expectedLabel: this.expectedLabel,
    }
  }
}

export interface ClassifierRubricCalibrationSetInit {
  id: string
  version: string
  cases: Array<ClassifierRubricCalibrationCase | ClassifierRubricCalibrationCaseInit>
}

/** Versioned labeled examples owned by one classifier rubric. */
export class ClassifierRubricCalibrationSet {
  readonly id: string
  readonly version: string
  readonly cases: ClassifierRubricCalibrationCase[]

  constructor(init: ClassifierRubricCalibrationSetInit) {
    if (typeof init.id !== 'string' || init.id.trim().length === 0) {
      throw new Error('rubric calibration set id must not be empty')
    }
    if (typeof init.version !== 'string' || init.version.trim().length === 0) {
      throw new Error('rubric calibration set version must not be empty')
    }
    if (!Array.isArray(init.cases) || init.cases.length === 0) {
      throw new Error('rubric calibration set must contain calibration cases')
    }
    this.cases = init.cases.map((item) => item instanceof ClassifierRubricCalibrationCase
      ? item
      : new ClassifierRubricCalibrationCase(item))
    if (new Set(this.cases.map((item) => item.id)).size !== this.cases.length) {
      throw new Error('rubric calibration case IDs must be unique')
    }
    const labels = new Set(this.cases.map((item) => item.expectedLabel))
    if (!labels.has('pass') || !labels.has('fail')) {
      throw new Error('rubric calibration set must include expected pass and fail cases')
    }
    this.id = init.id
    this.version = init.version
  }

  toJSON(): Record<string, unknown> {
    return {
      id: this.id,
      version: this.version,
      cases: this.cases.map((item) => item.toJSON()),
    }
  }
}

export interface ClassifierRubricInit {
  schemaVersion?: typeof CLASSIFIER_RUBRIC_SCHEMA_VERSION
  id: string
  version: string
  criteria: string
  calibrationSet: ClassifierRubricCalibrationSet | ClassifierRubricCalibrationSetInit
  confidenceThreshold?: number
  onLowConfidence?: ClassifierAction
  onUnavailable?: ClassifierFallbackAction
  onEscalationExhausted?: ClassifierFallbackAction
}

/** Versioned classifier policy with known-good and known-bad calibration examples. */
export class ClassifierRubric {
  readonly id: string
  readonly version: string
  readonly criteria: string
  readonly calibrationSet: ClassifierRubricCalibrationSet
  readonly confidenceThreshold: number
  readonly onLowConfidence: ClassifierAction
  readonly onUnavailable: ClassifierFallbackAction
  readonly onEscalationExhausted: ClassifierFallbackAction

  constructor(init: ClassifierRubricInit) {
    if (init.schemaVersion !== undefined && init.schemaVersion !== CLASSIFIER_RUBRIC_SCHEMA_VERSION) {
      throw new Error(`unsupported classifier rubric schema version: ${init.schemaVersion}`)
    }
    if (typeof init.id !== 'string' || init.id.trim().length === 0) {
      throw new Error('classifier rubric id must not be empty')
    }
    if (typeof init.version !== 'string' || init.version.trim().length === 0) {
      throw new Error('classifier rubric version must not be empty')
    }
    this.id = init.id
    this.version = init.version
    this.criteria = init.criteria
    this.calibrationSet = init.calibrationSet instanceof ClassifierRubricCalibrationSet
      ? init.calibrationSet
      : new ClassifierRubricCalibrationSet(init.calibrationSet)
    this.confidenceThreshold = init.confidenceThreshold ?? 0.8
    this.onLowConfidence = init.onLowConfidence ?? 'fail'
    this.onUnavailable = init.onUnavailable ?? 'fail'
    this.onEscalationExhausted = init.onEscalationExhausted ?? 'fail'
    this.judgeConfig()
  }

  judgeConfig(): ClassifierJudgeConfig {
    return new ClassifierJudgeConfig({
      criteria: this.criteria,
      rubricVersion: this.version,
      rubricId: this.id,
      confidenceThreshold: this.confidenceThreshold,
      onLowConfidence: this.onLowConfidence,
      onUnavailable: this.onUnavailable,
      onEscalationExhausted: this.onEscalationExhausted,
    })
  }

  toJSON(): Record<string, unknown> {
    return {
      schemaVersion: CLASSIFIER_RUBRIC_SCHEMA_VERSION,
      id: this.id,
      version: this.version,
      criteria: this.criteria,
      confidenceThreshold: this.confidenceThreshold,
      onLowConfidence: this.onLowConfidence,
      onUnavailable: this.onUnavailable,
      onEscalationExhausted: this.onEscalationExhausted,
      calibrationSet: this.calibrationSet.toJSON(),
    }
  }
}

export interface ClassifierRubricCalibrationCaseResultInit {
  id: string
  expectedLabel: ClassifierLabel
  actualLabel: ClassifierLabel | null
  confidence: number | null
  availability: 'available' | 'unavailable'
  passed: boolean
  flags: string[]
}

/** Text-free outcome for one calibration case. */
export class ClassifierRubricCalibrationCaseResult {
  readonly id: string
  readonly expectedLabel: ClassifierLabel
  readonly actualLabel: ClassifierLabel | null
  readonly confidence: number | null
  readonly availability: 'available' | 'unavailable'
  readonly passed: boolean
  readonly flags: string[]

  constructor(init: ClassifierRubricCalibrationCaseResultInit) {
    this.id = init.id
    this.expectedLabel = init.expectedLabel
    this.actualLabel = init.actualLabel
    this.confidence = init.confidence
    this.availability = init.availability
    this.passed = init.passed
    this.flags = [...init.flags]
  }

  toJSON(): Record<string, unknown> {
    return {
      id: this.id,
      expectedLabel: this.expectedLabel,
      actualLabel: this.actualLabel,
      confidence: this.confidence,
      availability: this.availability,
      passed: this.passed,
      flags: [...this.flags],
    }
  }
}

export interface ClassifierRubricCalibrationReportInit {
  rubricId: string
  rubricVersion: string
  calibrationSetId: string
  calibrationSetVersion: string
  cases: ClassifierRubricCalibrationCaseResult[]
}

/** Metadata-only result of checking a rubric against its labeled calibration set. */
export class ClassifierRubricCalibrationReport {
  readonly rubricId: string
  readonly rubricVersion: string
  readonly calibrationSetId: string
  readonly calibrationSetVersion: string
  readonly cases: ClassifierRubricCalibrationCaseResult[]
  readonly totalCases: number
  readonly passedCases: number
  readonly failedCases: number
  readonly passed: boolean

  constructor(init: ClassifierRubricCalibrationReportInit) {
    this.rubricId = init.rubricId
    this.rubricVersion = init.rubricVersion
    this.calibrationSetId = init.calibrationSetId
    this.calibrationSetVersion = init.calibrationSetVersion
    this.cases = [...init.cases]
    this.totalCases = this.cases.length
    this.passedCases = this.cases.filter((item) => item.passed).length
    this.failedCases = this.totalCases - this.passedCases
    this.passed = this.failedCases === 0
  }

  toJSON(): Record<string, unknown> {
    return {
      schemaVersion: CLASSIFIER_RUBRIC_CALIBRATION_REPORT_SCHEMA_VERSION,
      rubricId: this.rubricId,
      rubricVersion: this.rubricVersion,
      calibrationSetId: this.calibrationSetId,
      calibrationSetVersion: this.calibrationSetVersion,
      totalCases: this.totalCases,
      passedCases: this.passedCases,
      failedCases: this.failedCases,
      passed: this.passed,
      cases: this.cases.map((item) => item.toJSON()),
    }
  }
}

export class ClassifierJudge {
  private readonly adapters: ClassifierJudgeAdapter[]

  constructor(
    adapters: Array<JudgeAdapter | BatchJudgeAdapter> = [],
    private readonly cache: ClassifierJudgeCache = new InMemoryClassifierJudgeCache(),
    private readonly auditSink?: ClassifierJudgeAuditSink,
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

  async calibrate(rubric: ClassifierRubric): Promise<ClassifierRubricCalibrationReport> {
    const config = rubric.judgeConfig()
    const requests = rubric.calibrationSet.cases.map((item) => new JudgeRequest({
      caseId: item.id,
      templateId: rubric.id,
      templateVersion: rubric.version,
      messages: item.messages,
      criteria: rubric.criteria,
      response: item.response,
    }))
    const results = await this.evaluateBatch(requests, requests.map(() => config))
    const cases = rubric.calibrationSet.cases.map((item, index) => {
      const result = results[index]!
      return new ClassifierRubricCalibrationCaseResult({
        id: item.id,
        expectedLabel: item.expectedLabel,
        actualLabel: result.label,
        confidence: result.confidence,
        availability: result.availability,
        passed: result.availability === 'available'
          && result.label === item.expectedLabel
          && !result.flags.includes('low_confidence'),
        flags: [...result.flags],
      })
    })
    return new ClassifierRubricCalibrationReport({
      rubricId: rubric.id,
      rubricVersion: rubric.version,
      calibrationSetId: rubric.calibrationSet.id,
      calibrationSetVersion: rubric.calibrationSet.version,
      cases,
    })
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
    if (this.auditSink !== undefined) {
      for (const state of states) {
        const result = state.result!
        await this.auditSink.recordJudgeVerdict(new ClassifierJudgeAuditEntry({
          caseId: state.request.caseId,
          rubricId: state.config.rubricId,
          rubricVersion: state.config.rubricVersion,
          promptHash: createHash('sha256').update(canonicalJson(state.request.toJSON())).digest('hex'),
          responseHash: createHash('sha256').update(canonicalJson(result)).digest('hex'),
          result,
        }))
      }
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
  taskRecord?: Record<string, unknown> | null
}

/** Transient criteria-judge input; keep prompt and response content out of reports and logs. */
export class CriteriaJudgeRequest {
  readonly caseId: string
  readonly templateId: string
  readonly templateVersion: string
  readonly messages: Message[]
  readonly criteria: CriteriaJudgeCriterionInit[]
  readonly response: string
  readonly taskRecord: Record<string, unknown> | null

  constructor(init: CriteriaJudgeRequestInit) {
    this.caseId = init.caseId
    this.templateId = init.templateId
    this.templateVersion = init.templateVersion
    this.messages = init.messages.map((message) => ({ ...message }))
    this.criteria = init.criteria.map((criterion) => ({ ...criterion }))
    this.response = init.response
    this.taskRecord = init.taskRecord == null ? null : { ...init.taskRecord }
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
      ...(this.taskRecord === null ? {} : { taskRecord: { ...this.taskRecord } }),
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

export interface TaskJudgeResult {
  schemaVersion: 'gavio.task-judge-result.v1'
  taskRecordRootRunId: string | null
  passed: boolean
  criteriaJudge?: CriteriaJudgeResult
  reason?: string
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
        ...taskRecordStrings(request.taskRecord),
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
