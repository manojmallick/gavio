/** Prompt Registry + Evals foundation (F-EVAL-01/F-EVAL-02). */

import { createHash, createHmac } from 'node:crypto'
import { readFileSync } from 'node:fs'

import { GavioRequest } from '../request.js'
import { PromptLineage, Provider } from '../types.js'
import type { Message, PromptLineageInit, Provider as ProviderType } from '../types.js'
import {
  ClassifierJudge,
  ClassifierJudgeConfig,
  CriteriaJudge,
  CriteriaJudgeConfig,
  CriteriaJudgeRequest,
  JudgeRequest,
} from './judge.js'
import type {
  ClassifierJudgeConfigInit,
  ClassifierJudgeResult,
  CriteriaJudgeConfigInit,
  CriteriaJudgeResult,
  CriteriaJudgeRequestInit,
  TaskJudgeResult,
} from './judge.js'
import {
  PairwiseJudge,
  PairwiseJudgeConfig,
} from './pairwise-judge.js'
import type {
  PairwiseJudgeConfigInit,
  PairwiseJudgeResult,
} from './pairwise-judge.js'

const PLACEHOLDER = /{{\s*([A-Za-z_][A-Za-z0-9_.-]*)\s*}}/g
const SEMVER = /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$/

export const PROMPT_MANIFEST_SCHEMA_VERSION = 'gavio.prompt-registry.v2'
export const PROMPT_MANIFEST_SIGNATURE_ALGORITHM = 'HMAC-SHA256'

export interface PromptApprovalInit {
  status: string
  approvedBy?: string | null
  approvedAt?: string | null
  reviewers?: string[]
  reason?: string | null
  metadata?: Record<string, unknown>
}

export interface PromptManifestSignature {
  algorithm: typeof PROMPT_MANIFEST_SIGNATURE_ALGORITHM
  keyId: string
  value: string
}

export interface PromptManifest {
  schemaVersion?: string
  registryId?: string
  metadata?: Record<string, unknown>
  templates: PromptTemplateInit[]
  signature?: PromptManifestSignature
}

export interface PromptRegistryManifestOptions {
  verifySecret?: string | Buffer
  validateSemver?: boolean
}

export type PromptDiffChangeType = 'added' | 'removed' | 'changed'

export interface PromptDiffChange {
  path: string
  type: PromptDiffChangeType
  beforeHash?: string
  afterHash?: string
  before?: unknown
  after?: unknown
}

export interface PromptDiff {
  from: { id: string; version: string }
  to: { id: string; version: string }
  hasChanges: boolean
  changes: PromptDiffChange[]
}

export interface PromptTemplateInit {
  id: string
  version: string
  messages: Message[]
  requiredVariables?: string[]
  metadata?: Record<string, unknown>
  approval?: PromptApprovalInit | null
}

export interface RenderedPrompt {
  messages: Message[]
  lineage: PromptLineage
  toRequest(options: {
    model: string
    provider?: ProviderType | string
    metadata?: Record<string, unknown>
    options?: Record<string, unknown>
  }): GavioRequest
}

export class PromptTemplate {
  readonly id: string
  readonly version: string
  readonly messages: Message[]
  readonly requiredVariables: string[]
  readonly metadata: Record<string, unknown>
  readonly approval: PromptApprovalInit | null

  constructor(init: PromptTemplateInit) {
    this.id = init.id
    this.version = init.version
    this.messages = init.messages.map((message) => ({ ...message }))
    this.requiredVariables = [...(init.requiredVariables ?? [])]
    this.metadata = { ...(init.metadata ?? {}) }
    this.approval = init.approval === undefined || init.approval === null ? null : {
      status: init.approval.status,
      approvedBy: init.approval.approvedBy ?? undefined,
      approvedAt: init.approval.approvedAt ?? undefined,
      reviewers: [...(init.approval.reviewers ?? [])],
      reason: init.approval.reason ?? undefined,
      metadata: { ...(init.approval.metadata ?? {}) },
    }
  }

  placeholders(): Set<string> {
    const found = new Set<string>()
    for (const message of this.messages) {
      for (const value of Object.values(message)) {
        if (typeof value !== 'string') continue
        for (const match of value.matchAll(PLACEHOLDER)) found.add(match[1]!)
      }
    }
    return found
  }

  render(variables: Record<string, unknown>): RenderedPrompt {
    const required = new Set([...this.requiredVariables, ...this.placeholders()])
    const missing = [...required].filter((key) => !(key in variables)).sort()
    if (missing.length > 0) {
      throw new Error(`prompt template ${this.id}@${this.version} missing variables: ${missing.join(', ')}`)
    }
    const messages = this.messages.map((message) => {
      const rendered: Record<string, unknown> = {}
      for (const [key, value] of Object.entries(message)) {
        rendered[key] = renderValue(value, variables)
      }
      return rendered as Message
    })
    const lineage = new PromptLineage({
      templateId: this.id,
      templateVersion: this.version,
      variables: { ...variables },
      ragChunks: [],
    })
    return {
      messages,
      lineage,
      toRequest: (options) => new GavioRequest({
        messages: messages.map((message) => ({ ...message })),
        model: options.model,
        provider: options.provider ?? Provider.MOCK,
        metadata: options.metadata ?? {},
        options: options.options ?? {},
        lineage,
      }),
    }
  }

  toJSON(): PromptTemplateInit {
    const data: PromptTemplateInit = {
      id: this.id,
      version: this.version,
      messages: this.messages.map((message) => ({ ...message })),
      requiredVariables: [...this.requiredVariables],
      metadata: { ...this.metadata },
    }
    if (this.approval !== null) data.approval = cloneApproval(this.approval)
    return data
  }

  diff(other: PromptTemplate): PromptDiff {
    return diffPromptTemplates(this, other)
  }
}

export class PromptRegistry {
  private readonly templates = new Map<string, PromptTemplate>()
  private readonly latest = new Map<string, string>()

  constructor(templates: Array<PromptTemplate | PromptTemplateInit> = []) {
    for (const template of templates) this.register(template)
  }

  register(template: PromptTemplate | PromptTemplateInit): PromptTemplate {
    const parsed = template instanceof PromptTemplate ? template : new PromptTemplate(template)
    this.templates.set(key(parsed.id, parsed.version), parsed)
    this.latest.set(parsed.id, this.resolveLatestAfterRegister(parsed.id, parsed.version))
    return parsed
  }

  get(templateId: string, version?: string | null): PromptTemplate {
    const resolved = this.resolveVersion(templateId, version ?? null)
    if (resolved === undefined) throw new Error(`prompt template not found: ${templateId}@latest`)
    const template = this.templates.get(key(templateId, resolved))
    if (template === undefined) throw new Error(`prompt template not found: ${templateId}@${resolved}`)
    return template
  }

  render(templateId: string, variables: Record<string, unknown>, version?: string | null): RenderedPrompt {
    return this.get(templateId, version).render(variables)
  }

  versions(templateId: string): string[] {
    return [...this.templates.values()]
      .filter((template) => template.id === templateId)
      .map((template) => template.version)
      .sort(compareVersionStrings)
  }

  diff(templateId: string, fromVersion: string, toVersion?: string | null): PromptDiff {
    return this.get(templateId, fromVersion).diff(this.get(templateId, toVersion))
  }

  toManifest(options: {
    registryId?: string
    metadata?: Record<string, unknown>
    signSecret?: string | Buffer
    keyId?: string
  } = {}): PromptManifest {
    const manifest: PromptManifest = {
      schemaVersion: PROMPT_MANIFEST_SCHEMA_VERSION,
      registryId: options.registryId ?? 'default',
      metadata: { ...(options.metadata ?? {}) },
      templates: [...this.templates.values()]
        .sort((left, right) => left.id.localeCompare(right.id) || compareVersionStrings(left.version, right.version))
        .map((template) => template.toJSON()),
    }
    return options.signSecret === undefined
      ? manifest
      : signPromptManifest(manifest, options.signSecret, options.keyId ?? 'local')
  }

  static fromManifest(manifest: PromptManifest, options: PromptRegistryManifestOptions = {}): PromptRegistry {
    if (options.verifySecret !== undefined && !verifyPromptManifestSignature(manifest, options.verifySecret)) {
      throw new Error('prompt manifest signature verification failed')
    }
    const validate = options.validateSemver ?? manifest.schemaVersion === PROMPT_MANIFEST_SCHEMA_VERSION
    const registry = new PromptRegistry()
    for (const rawTemplate of manifest.templates) {
      if (validate) validateSemanticVersion(rawTemplate.version)
      registry.register(rawTemplate)
    }
    return registry
  }

  static fromFile(path: string | URL, options: PromptRegistryManifestOptions = {}): PromptRegistry {
    const manifest = JSON.parse(readFileSync(path, 'utf8')) as PromptManifest
    return PromptRegistry.fromManifest(manifest, options)
  }

  private resolveVersion(templateId: string, selector: string | null): string | undefined {
    if (selector === null || selector === 'latest') return this.latest.get(templateId)
    if (this.templates.has(key(templateId, selector))) return selector
    const candidates = [...this.templates.values()]
      .filter((template) => template.id === templateId && parseSemver(template.version) !== null)
      .map((template) => template.version)
      .sort(compareVersionStrings)
      .reverse()
    return candidates.find((candidate) => matchesSemverSelector(candidate, selector)) ?? selector
  }

  private resolveLatestAfterRegister(templateId: string, registered: string): string {
    const versions = [...this.templates.values()]
      .filter((template) => template.id === templateId)
      .map((template) => template.version)
    const semverVersions = versions.filter((version) => parseSemver(version) !== null)
    if (semverVersions.length === versions.length) {
      return semverVersions.sort(compareVersionStrings).at(-1) ?? registered
    }
    return registered
  }
}

export type EvalAssertionType =
  | 'contains'
  | 'not_contains'
  | 'equals'
  | 'regex'
  | 'required_tools'
  | 'forbidden_tools'
  | 'ordered_tools'
  | 'max_steps'

export interface EvalCompletion {
  output: string
  toolRuntimeRecord?: Record<string, unknown> | null
  taskRecord?: Record<string, unknown> | null
}

export interface EvalAssertionInit {
  type: EvalAssertionType
  value: unknown
  caseSensitive?: boolean
}

export interface EvalAssertionResult {
  type: EvalAssertionType
  passed: boolean
  expected: unknown
  reason: string
}

export class EvalAssertion {
  readonly type: EvalAssertionType
  readonly value: unknown
  readonly caseSensitive: boolean

  constructor(init: EvalAssertionInit) {
    this.type = init.type
    this.value = init.value
    this.caseSensitive = init.caseSensitive ?? false
  }

  check(output: string, toolRuntimeRecord?: Record<string, unknown> | null): EvalAssertionResult {
    const expected = this.value
    if (
      this.type === 'required_tools'
      || this.type === 'forbidden_tools'
      || this.type === 'ordered_tools'
    ) {
      const expectedTools = expectedToolNames(expected, this.type)
      const names = toolRuntimeNames(toolRuntimeRecord)
      let passed = false
      if (names !== null) {
        if (this.type === 'required_tools') {
          passed = expectedTools.every((tool) => names.includes(tool))
        } else if (this.type === 'forbidden_tools') {
          passed = expectedTools.every((tool) => !names.includes(tool))
        } else {
          let nextExpected = 0
          for (const tool of names) {
            if (
              nextExpected < expectedTools.length
              && tool === expectedTools[nextExpected]
            ) nextExpected += 1
          }
          passed = nextExpected === expectedTools.length
        }
      }
      return {
        type: this.type,
        passed,
        expected,
        reason: names === null
          ? `${this.type} assertion requires a valid Tool Runtime replay record`
          : passed
            ? 'passed'
            : `${this.type} assertion failed`,
      }
    }
    if (this.type === 'max_steps') {
      if (typeof expected !== 'number' || !Number.isInteger(expected) || expected < 0) {
        throw new Error('max_steps assertion value must be a nonnegative integer')
      }
      const names = toolRuntimeNames(toolRuntimeRecord)
      const passed = names !== null && names.length <= expected
      return {
        type: this.type,
        passed,
        expected,
        reason: names === null
          ? 'max_steps assertion requires a valid Tool Runtime replay record'
          : passed
            ? 'passed'
            : 'max_steps assertion failed',
      }
    }
    const expectedText = String(expected)
    let passed: boolean
    if (this.type === 'regex') {
      passed = new RegExp(expectedText).test(output)
    } else if (this.type === 'equals') {
      passed = cmp(output, expectedText, this.caseSensitive)
    } else if (this.type === 'not_contains') {
      passed = !haystack(output, this.caseSensitive)
        .includes(needle(expectedText, this.caseSensitive))
    } else if (this.type === 'contains') {
      passed = haystack(output, this.caseSensitive)
        .includes(needle(expectedText, this.caseSensitive))
    } else {
      throw new Error(`unsupported eval assertion type: ${this.type}`)
    }
    return {
      type: this.type,
      passed,
      expected,
      reason: passed ? 'passed' : `${this.type} assertion failed`,
    }
  }
}

function expectedToolNames(value: unknown, assertionType: string): string[] {
  if (
    !Array.isArray(value)
    || !value.every((tool) => typeof tool === 'string' && tool.length > 0)
  ) {
    throw new Error(`${assertionType} assertion value must be a list of tool names`)
  }
  return value
}

function toolRuntimeNames(record?: Record<string, unknown> | null): string[] | null {
  if (record == null || !Array.isArray(record.records)) return null
  const names: string[] = []
  for (const call of record.records) {
    if (
      !isRecord(call)
      || typeof call.name !== 'string'
      || call.name.length === 0
    ) return null
    names.push(call.name)
  }
  return names
}

function normalizeEvalCompletion(
  value: string | EvalCompletion,
): {
  output: string
  toolRuntimeRecord: Record<string, unknown> | null
  taskRecord: Record<string, unknown> | null
} {
  if (typeof value === 'string') return { output: value, toolRuntimeRecord: null, taskRecord: null }
  if (!isRecord(value) || typeof value.output !== 'string') {
    throw new Error('eval completion must return a string or an object with string output')
  }
  return {
    output: value.output,
    toolRuntimeRecord: isRecord(value.toolRuntimeRecord) ? value.toolRuntimeRecord : null,
    taskRecord: isRecord(value.taskRecord) ? value.taskRecord : null,
  }
}

function taskRecordRootRunId(taskRecord: Record<string, unknown> | null): string | null {
  if (taskRecord === null) return null
  const rootRunId = taskRecord.rootRunId ?? taskRecord.root_run_id
  return typeof rootRunId === 'string' && rootRunId.trim().length > 0
    ? rootRunId.trim()
    : null
}

export interface EvalCaseInit {
  id: string
  templateId: string
  templateVersion?: string | null
  variables: Record<string, unknown>
  assertions: EvalAssertionInit[]
  metadata?: Record<string, unknown>
  triage?: EvalFailureTriageInit | null
  judge?: ClassifierJudgeConfigInit | CriteriaJudgeConfigInit | PairwiseJudgeConfigInit | null
  taskJudge?: CriteriaJudgeConfigInit | null
}

export interface EvalFailureTriageInit {
  category?: string | null
  severity?: string | null
  owner?: string | null
  action?: string | null
  notes?: string | null
  metadata?: Record<string, unknown>
}

export interface EvalFailureTriage {
  category?: string
  severity?: string
  owner?: string
  action?: string
  notes?: string
  metadata?: Record<string, unknown>
}

export class EvalCase {
  readonly id: string
  readonly templateId: string
  readonly templateVersion: string | null
  readonly variables: Record<string, unknown>
  readonly assertions: EvalAssertion[]
  readonly metadata: Record<string, unknown>
  readonly triage: EvalFailureTriage | null
  readonly judge: ClassifierJudgeConfig | CriteriaJudgeConfig | PairwiseJudgeConfig | null
  readonly taskJudge: CriteriaJudgeConfig | null

  constructor(init: EvalCaseInit) {
    this.id = init.id
    this.templateId = init.templateId
    this.templateVersion = init.templateVersion ?? null
    this.variables = { ...init.variables }
    this.assertions = init.assertions.map((assertion) => new EvalAssertion(assertion))
    this.metadata = sanitizeWorkflowMetadata(init.metadata ?? {})
    const triage = init.triage ?? (isRecord(init.metadata?.triage) ? init.metadata.triage : null)
    this.triage = triage === null ? null : normalizeTriage(triage as EvalFailureTriageInit)
    this.judge = init.judge == null
      ? null
      : init.judge.type === 'criteria'
        ? new CriteriaJudgeConfig(init.judge)
        : init.judge.type === 'pairwise'
          ? new PairwiseJudgeConfig(init.judge)
          : new ClassifierJudgeConfig(init.judge as ClassifierJudgeConfigInit)
    this.taskJudge = init.taskJudge == null ? null : new CriteriaJudgeConfig(init.taskJudge)
  }
}

export interface EvalCaseResult {
  id: string
  templateId: string
  templateVersion: string
  passed: boolean
  score: number
  outputHash: string
  assertions: EvalAssertionResult[]
  lineage: PromptLineageInit
  triage?: EvalFailureTriage
  judge?: ClassifierJudgeResult
  criteriaJudge?: CriteriaJudgeResult
  pairwiseJudge?: PairwiseJudgeResult
  taskJudge?: TaskJudgeResult
}

export interface EvalReport {
  suiteId: string
  totalCases: number
  passedCases: number
  failedCases: number
  score: number
  cases: EvalCaseResult[]
  taskJudgeCount?: number
  taskSuccessCount?: number
  taskSuccessRate?: number
}

export type CompletionFn = (
  prompt: RenderedPrompt,
  testCase: EvalCase,
) => string | EvalCompletion | Promise<string | EvalCompletion>

export class EvalSuite {
  readonly id: string
  readonly cases: EvalCase[]

  constructor(init: { id: string; cases: Array<EvalCase | EvalCaseInit> }) {
    this.id = init.id
    this.cases = init.cases.map((testCase) => testCase instanceof EvalCase ? testCase : new EvalCase(testCase))
  }

  async run(
    registry: PromptRegistry,
    complete: CompletionFn,
    options: {
      judge?: ClassifierJudge
      criteriaJudge?: CriteriaJudge
      pairwiseJudge?: PairwiseJudge
    } = {},
  ): Promise<EvalReport> {
    const prepared: Array<{
      testCase: EvalCase
      prompt: RenderedPrompt
      output: string
      toolRuntimeRecord: Record<string, unknown> | null
      taskRecord: Record<string, unknown> | null
      assertions: EvalAssertionResult[]
      judgeIndex?: number
      criteriaJudgeResult?: CriteriaJudgeResult
      pairwiseJudgeResult?: PairwiseJudgeResult
      taskJudgeResult?: TaskJudgeResult
    }> = []
    const requests: JudgeRequest[] = []
    const configs: ClassifierJudgeConfig[] = []
    for (const testCase of this.cases) {
      const prompt = registry.render(testCase.templateId, testCase.variables, testCase.templateVersion)
      const completion = normalizeEvalCompletion(await complete(prompt, testCase))
      const { output, toolRuntimeRecord, taskRecord } = completion
      const assertions = testCase.assertions.map((assertion) =>
        assertion.check(output, toolRuntimeRecord),
      )
      const preparedCase: (typeof prepared)[number] = {
        testCase,
        prompt,
        output,
        toolRuntimeRecord,
        taskRecord,
        assertions,
      }
      if (testCase.judge !== null) {
        if (testCase.judge instanceof CriteriaJudgeConfig) {
          const request = new CriteriaJudgeRequest({
            caseId: testCase.id,
            templateId: testCase.templateId,
            templateVersion: prompt.lineage.templateVersion ?? '',
            messages: prompt.messages,
            criteria: testCase.judge.criteria,
            response: output,
          })
          preparedCase.criteriaJudgeResult = await (options.criteriaJudge ?? new CriteriaJudge())
            .evaluate(request, testCase.judge)
        } else if (testCase.judge instanceof PairwiseJudgeConfig) {
          const candidateVersion = prompt.lineage.templateVersion ?? ''
          const versions = registry.versions(testCase.templateId)
          const versionIndex = versions.indexOf(candidateVersion)
          if (versionIndex < 0) {
            throw new Error(`pairwise judge could not resolve candidate version ${testCase.templateId}@${candidateVersion}`)
          }
          if (versionIndex === 0) {
            throw new Error(`pairwise judge requires a previous registered prompt version for ${testCase.templateId}@${candidateVersion}`)
          }
          const baselineVersion = versions[versionIndex - 1]!
          const baselinePrompt = registry.render(testCase.templateId, testCase.variables, baselineVersion)
          const baselineOutput = normalizeEvalCompletion(await complete(baselinePrompt, testCase)).output
          const activeJudge = options.pairwiseJudge ?? new PairwiseJudge()
          preparedCase.pairwiseJudgeResult = await activeJudge.evaluate({
            caseId: testCase.id,
            templateId: testCase.templateId,
            messages: prompt.messages,
            config: testCase.judge,
            candidateResponse: output,
            baselineResponse: baselineOutput,
            candidateVersion,
            baselineVersion,
          })
        } else {
          preparedCase.judgeIndex = requests.length
          requests.push(new JudgeRequest({
            caseId: testCase.id,
            templateId: testCase.templateId,
            templateVersion: prompt.lineage.templateVersion ?? '',
            messages: prompt.messages,
            criteria: testCase.judge.criteria,
            response: output,
          }))
          configs.push(testCase.judge)
        }
      }
      if (testCase.taskJudge !== null) {
        const rootRunId = taskRecordRootRunId(taskRecord)
        if (rootRunId === null) {
          preparedCase.taskJudgeResult = {
            schemaVersion: 'gavio.task-judge-result.v1',
            taskRecordRootRunId: null,
            passed: false,
            reason: taskRecord === null ? 'task_record_missing' : 'task_record_invalid',
          }
        } else {
          const request = new CriteriaJudgeRequest({
            caseId: testCase.id,
            templateId: testCase.templateId,
            templateVersion: prompt.lineage.templateVersion ?? '',
            messages: prompt.messages,
            criteria: testCase.taskJudge.criteria,
            response: output,
            taskRecord,
          })
          const criteriaJudge = await (options.criteriaJudge ?? new CriteriaJudge())
            .evaluate(request, testCase.taskJudge)
          preparedCase.taskJudgeResult = {
            schemaVersion: 'gavio.task-judge-result.v1',
            taskRecordRootRunId: rootRunId,
            passed: criteriaJudge.passed,
            criteriaJudge,
          }
        }
      }
      prepared.push(preparedCase)
    }

    const judgeResults = requests.length > 0
      ? await (options.judge ?? new ClassifierJudge()).evaluateBatch(requests, configs)
      : []
    const cases: EvalCaseResult[] = []
    for (const item of prepared) {
      const judgeResult = item.judgeIndex === undefined ? undefined : judgeResults[item.judgeIndex]
      const { testCase, prompt, output, assertions } = item
      const passedAssertions = assertions.filter((assertion) => assertion.passed).length
      const criteriaJudgeResult = item.criteriaJudgeResult
      const pairwiseJudgeResult = item.pairwiseJudgeResult
      const taskJudgeResult = item.taskJudgeResult
      const passedCriteria = criteriaJudgeResult?.results.filter((result) => result.passed).length ?? 0
      const taskCriteria = taskJudgeResult?.criteriaJudge
      const passedTaskCriteria = taskCriteria?.results.filter((result) => result.passed).length ?? 0
      const passed = assertions.every((assertion) => assertion.passed)
        && (judgeResult?.passed ?? true)
        && (criteriaJudgeResult?.passed ?? true)
        && (pairwiseJudgeResult?.passed ?? true)
        && (taskJudgeResult?.passed ?? true)
      const checkCount = assertions.length
        + (criteriaJudgeResult?.results.length ?? 0)
        + (taskCriteria?.results.length ?? (taskJudgeResult === undefined ? 0 : 1))
        + (judgeResult === undefined ? 0 : 1)
        + (pairwiseJudgeResult === undefined ? 0 : 1)
      const score = checkCount === 0
        ? 0
        : round8((passedAssertions + passedCriteria + passedTaskCriteria + (judgeResult?.passed ? 1 : 0)
          + (pairwiseJudgeResult?.passed ? 1 : 0)) / checkCount)
      const result: EvalCaseResult = {
        id: testCase.id,
        templateId: testCase.templateId,
        templateVersion: prompt.lineage.templateVersion ?? '',
        passed,
        score,
        outputHash: createHash('sha256').update(output, 'utf8').digest('hex'),
        assertions,
        lineage: prompt.lineage.toJSON(),
      }
      if (!passed && testCase.triage !== null) result.triage = testCase.triage
      if (judgeResult !== undefined) result.judge = judgeResult
      if (criteriaJudgeResult !== undefined) result.criteriaJudge = criteriaJudgeResult
      if (pairwiseJudgeResult !== undefined) result.pairwiseJudge = pairwiseJudgeResult
      if (taskJudgeResult !== undefined) result.taskJudge = taskJudgeResult
      cases.push(result)
    }
    const passedCases = cases.filter((testCase) => testCase.passed).length
    const taskJudgeCount = cases.filter((testCase) => testCase.taskJudge !== undefined).length
    const taskSuccessCount = cases.filter((testCase) => testCase.taskJudge?.passed === true).length
    const report: EvalReport = {
      suiteId: this.id,
      totalCases: cases.length,
      passedCases,
      failedCases: cases.length - passedCases,
      score: cases.length === 0 ? 0 : round8(cases.reduce((sum, c) => sum + c.score, 0) / cases.length),
      cases,
    }
    if (taskJudgeCount > 0) {
      report.taskJudgeCount = taskJudgeCount
      report.taskSuccessCount = taskSuccessCount
      report.taskSuccessRate = round8(taskSuccessCount / taskJudgeCount)
    }
    return report
  }
}

export interface PromptEvalLinkInit {
  promptId?: string
  templateId?: string
  promptVersion?: string
  templateVersion?: string
  suiteId?: string
  evalSuiteId?: string
  baselineScore?: number | null
  failUnder?: number | null
  maxRegression?: number
  metadata?: Record<string, unknown>
}

export interface PromptEvalLink {
  promptId: string
  promptVersion: string
  suiteId: string
  baselineScore?: number | null
  failUnder?: number | null
  maxRegression: number
  metadata?: Record<string, unknown>
}

export interface PromptVersionGate {
  promptId: string
  promptVersion: string
  suiteId: string
  passed: boolean
  score: number
  totalCases: number
  passedCases: number
  failedCases: string[]
  reasons: string[]
  baselineScore?: number | null
  failUnder?: number | null
  maxRegression: number
  scoreDelta?: number | null
  taskJudgeCount?: number
  taskSuccessCount?: number
  taskSuccessRate?: number
}

export interface PromptWorkflowResult {
  passed: boolean
  links: PromptEvalLink[]
  gates: PromptVersionGate[]
}

export interface PromptReleaseBundle {
  schemaVersion: 'gavio.prompt-release-bundle.v1'
  bundleId: string
  prompt: { id: string; version: string }
  generatedAt: string
  manifest: Record<string, unknown>
  passed: boolean
  gates: PromptVersionGate[]
  evalReports: EvalReport[]
  promptDiff?: PromptDiff
  metadata?: Record<string, unknown>
}

export function promptEvalLink(init: PromptEvalLinkInit): PromptEvalLink {
  const promptId = init.promptId ?? init.templateId
  const promptVersion = init.promptVersion ?? init.templateVersion
  const suiteId = init.suiteId ?? init.evalSuiteId
  if (promptId === undefined || promptVersion === undefined || suiteId === undefined) {
    throw new Error('prompt eval link requires promptId, promptVersion, and suiteId')
  }
  const link: PromptEvalLink = {
    promptId,
    promptVersion,
    suiteId,
    maxRegression: init.maxRegression ?? 0,
  }
  if (init.baselineScore !== undefined) link.baselineScore = init.baselineScore
  if (init.failUnder !== undefined) link.failUnder = init.failUnder
  if (init.metadata !== undefined && Object.keys(init.metadata).length > 0) {
    link.metadata = sanitizeWorkflowMetadata(init.metadata)
  }
  return link
}

export {
  ClassifierJudge,
  ClassifierJudgeAuditEntry,
  ClassifierJudgeBatchResponse,
  ClassifierJudgeBatchResult,
  ClassifierJudgeConfig,
  CriteriaJudge,
  CriteriaJudgeConfig,
  CriteriaJudgeRequest,
  ClassifierRubric,
  ClassifierRubricCalibrationCase,
  ClassifierRubricCalibrationCaseResult,
  ClassifierRubricCalibrationReport,
  ClassifierRubricCalibrationSet,
  InMemoryClassifierJudgeCache,
  JudgeRequest,
} from './judge.js'
export {
  PAIRWISE_REQUEST_SCHEMA_VERSION,
  PAIRWISE_RESPONSE_SCHEMA_VERSION,
  PAIRWISE_RESULT_SCHEMA_VERSION,
  PairwiseJudge,
  PairwiseJudgeConfig,
  PairwiseJudgeRequest,
  PairwiseJudgeResponse,
  resolvePairwiseWinner,
} from './pairwise-judge.js'
export {
  CLASSIFIER_BATCH_RESPONSE_SCHEMA_VERSION,
  CLASSIFIER_JUDGE_CACHE_KEY_SCHEMA_VERSION,
  CLASSIFIER_RUBRIC_CALIBRATION_REPORT_SCHEMA_VERSION,
  CLASSIFIER_RUBRIC_SCHEMA_VERSION,
  CLASSIFIER_REQUEST_SCHEMA_VERSION,
  CLASSIFIER_RESPONSE_SCHEMA_VERSION,
  CLASSIFIER_RESULT_SCHEMA_VERSION,
  CRITERIA_REQUEST_SCHEMA_VERSION,
  CRITERIA_RESPONSE_SCHEMA_VERSION,
  CRITERIA_RESULT_SCHEMA_VERSION,
  ClassifierJudgeResponse,
  CriteriaJudgeResponse,
  CriteriaJudgeVerdict,
  JudgeUnavailableError,
} from './judge.js'
export type {
  BatchJudgeAdapter,
  ClassifierJudgeCache,
  ClassifierJudgeAuditSink,
  ClassifierJudgeAuditEntryInit,
  ClassifierJudgeAdapter,
  ClassifierAction,
  ClassifierJudgeBatchResponseInit,
  ClassifierJudgeBatchResultInit,
  ClassifierFallbackAction,
  ClassifierRubricInit,
  ClassifierRubricCalibrationCaseInit,
  ClassifierRubricCalibrationCaseResultInit,
  ClassifierRubricCalibrationReportInit,
  ClassifierRubricCalibrationSetInit,
  CriteriaJudgeAdapter,
  CriteriaJudgeCriterionInit,
  CriteriaJudgeOutcomeInit,
  CriteriaJudgeResponseInit,
  CriteriaJudgeResult,
  CriteriaJudgeVerdictInit,
  CriteriaVerdictValue,
  ClassifierJudgeResponseInit,
  JudgeAdapter,
  JudgeRequestInit,
} from './judge.js'
export type {
  ClassifierJudgeConfigInit,
  ClassifierJudgeResult,
  CriteriaJudgeConfigInit,
  CriteriaJudgeRequestInit,
  TaskJudgeResult,
}

export type {
  PairwiseJudgeAdapter,
  PairwiseJudgeConfigInit,
  PairwiseJudgeRequestInit,
  PairwiseJudgeResponseInit,
  PairwiseJudgeResult,
  PairwiseOrder,
  PairwisePreference,
  PairwiseWinner,
} from './pairwise-judge.js'

export function evaluatePromptVersionGate(report: EvalReport, link: PromptEvalLink | PromptEvalLinkInit): PromptVersionGate {
  const parsed = 'promptId' in link && 'promptVersion' in link && 'suiteId' in link
    ? link as PromptEvalLink
    : promptEvalLink(link)
  const cases = report.suiteId === parsed.suiteId
    ? report.cases.filter((testCase) => testCase.templateId === parsed.promptId && testCase.templateVersion === parsed.promptVersion)
    : []
  const failedCases = cases.filter((testCase) => !testCase.passed).map((testCase) => testCase.id)
  const score = cases.length === 0 ? 0 : round8(cases.reduce((sum, testCase) => sum + testCase.score, 0) / cases.length)
  const taskJudgeCases = cases.filter((testCase) => testCase.taskJudge !== undefined)
  const taskSuccessCount = taskJudgeCases.filter((testCase) => testCase.taskJudge?.passed === true).length
  const reasons: string[] = []
  if (cases.length === 0) reasons.push(`no eval cases found for ${parsed.promptId}@${parsed.promptVersion} in ${parsed.suiteId}`)
  if (failedCases.length > 0) reasons.push(`${failedCases.length} linked eval case(s) failed`)
  if (parsed.failUnder !== undefined && parsed.failUnder !== null && score < parsed.failUnder) {
    reasons.push(`score ${score.toFixed(8)} is below fail-under ${parsed.failUnder.toFixed(8)}`)
  }
  let scoreDelta: number | null | undefined
  if (parsed.baselineScore !== undefined && parsed.baselineScore !== null) {
    scoreDelta = round8(score - parsed.baselineScore)
    if (scoreDelta < -parsed.maxRegression) {
      reasons.push(`score regression ${scoreDelta.toFixed(8)} exceeds allowed ${parsed.maxRegression.toFixed(8)}`)
    }
  }
  const gate: PromptVersionGate = {
    promptId: parsed.promptId,
    promptVersion: parsed.promptVersion,
    suiteId: parsed.suiteId,
    passed: reasons.length === 0,
    score,
    totalCases: cases.length,
    passedCases: cases.filter((testCase) => testCase.passed).length,
    failedCases,
    reasons,
    baselineScore: parsed.baselineScore,
    failUnder: parsed.failUnder,
    maxRegression: parsed.maxRegression,
    scoreDelta,
  }
  if (taskJudgeCases.length > 0) {
    gate.taskJudgeCount = taskJudgeCases.length
    gate.taskSuccessCount = taskSuccessCount
    gate.taskSuccessRate = round8(taskSuccessCount / taskJudgeCases.length)
  }
  return gate
}

export function evaluatePromptWorkflow(report: EvalReport, links: Array<PromptEvalLink | PromptEvalLinkInit>): PromptWorkflowResult {
  const parsedLinks = links.map((link) => 'promptId' in link && 'promptVersion' in link && 'suiteId' in link
    ? link as PromptEvalLink
    : promptEvalLink(link))
  const gates = parsedLinks.map((link) => evaluatePromptVersionGate(report, link))
  return { passed: gates.every((gate) => gate.passed), links: parsedLinks, gates }
}

export function promptEvalLinksFromManifest(manifest: PromptManifest): PromptEvalLink[] {
  const links: PromptEvalLink[] = []
  const manifestLinks = (manifest as PromptManifest & { promptEvalLinks?: unknown[]; evalLinks?: unknown[] }).promptEvalLinks
    ?? (manifest as PromptManifest & { evalLinks?: unknown[] }).evalLinks
    ?? []
  for (const raw of manifestLinks) {
    if (isRecord(raw)) links.push(promptEvalLink(raw as PromptEvalLinkInit))
  }
  for (const template of manifest.templates) {
    const candidates: unknown[] = []
    for (const keyName of ['promptEvalLinks', 'evalLinks', 'evals']) {
      const value = (template as unknown as Record<string, unknown>)[keyName]
      if (Array.isArray(value)) candidates.push(...value)
    }
    for (const keyName of ['promptEvalLinks', 'evalLinks', 'evals']) {
      const value = template.metadata?.[keyName]
      if (Array.isArray(value)) candidates.push(...value)
    }
    for (const raw of candidates) {
      if (!isRecord(raw)) continue
      links.push(promptEvalLink({
        ...raw,
        promptId: (raw.promptId as string | undefined) ?? (raw.templateId as string | undefined) ?? template.id,
        promptVersion: (raw.promptVersion as string | undefined) ?? (raw.templateVersion as string | undefined) ?? template.version,
      }))
    }
  }
  return links
}

export function buildPromptReleaseBundle(options: {
  manifest: PromptManifest
  promptId: string
  promptVersion: string
  reports: EvalReport[]
  links?: Array<PromptEvalLink | PromptEvalLinkInit>
  fromVersion?: string | null
  generatedAt?: string
  bundleId?: string
  metadata?: Record<string, unknown>
}): PromptReleaseBundle {
  const registry = PromptRegistry.fromManifest(options.manifest, { validateSemver: false })
  const target = registry.get(options.promptId, options.promptVersion)
  const versions = registry.versions(options.promptId).filter((version) => version !== target.version)
  const fromVersion = options.fromVersion ?? versions.at(-1) ?? null
  const diff = fromVersion === null ? undefined : registry.diff(options.promptId, fromVersion, target.version)
  const links = (options.links ?? promptEvalLinksFromManifest(options.manifest))
    .map((link) => 'promptId' in link && 'promptVersion' in link && 'suiteId' in link ? link as PromptEvalLink : promptEvalLink(link))
    .filter((link) => link.promptId === options.promptId && link.promptVersion === options.promptVersion)
  const gates = options.reports.flatMap((report) => links
    .filter((link) => link.suiteId === report.suiteId)
    .map((link) => evaluatePromptVersionGate(report, link)))
  const bundle: PromptReleaseBundle = {
    schemaVersion: 'gavio.prompt-release-bundle.v1',
    bundleId: options.bundleId ?? `${options.promptId}@${options.promptVersion}`,
    prompt: { id: options.promptId, version: options.promptVersion },
    generatedAt: options.generatedAt ?? new Date().toISOString().replace(/\.\d{3}Z$/, 'Z'),
    manifest: manifestIdentity(options.manifest),
    passed: gates.every((gate) => gate.passed),
    gates,
    evalReports: options.reports,
  }
  if (diff !== undefined) bundle.promptDiff = diff
  if (options.metadata !== undefined && Object.keys(options.metadata).length > 0) {
    bundle.metadata = sanitizeWorkflowMetadata(options.metadata)
  }
  return bundle
}

function key(id: string, version: string): string {
  return `${id}@${version}`
}

function renderValue(value: unknown, variables: Record<string, unknown>): unknown {
  if (typeof value !== 'string') return value
  return value.replace(PLACEHOLDER, (_match, name: string) => String(variables[name]))
}

function cmp(left: string, right: string, caseSensitive: boolean): boolean {
  return caseSensitive ? left === right : left.toLowerCase() === right.toLowerCase()
}

function haystack(value: string, caseSensitive: boolean): string {
  return caseSensitive ? value : value.toLowerCase()
}

function needle(value: string, caseSensitive: boolean): string {
  return caseSensitive ? value : value.toLowerCase()
}

function round8(value: number): number {
  return Math.round(value * 1e8) / 1e8
}

export function diffPromptTemplates(before: PromptTemplate, after: PromptTemplate): PromptDiff {
  const changes: PromptDiffChange[] = []
  const maxMessages = Math.max(before.messages.length, after.messages.length)
  for (let idx = 0; idx < maxMessages; idx += 1) {
    const path = `messages[${idx}]`
    const beforeMessage = before.messages[idx]
    const afterMessage = after.messages[idx]
    if (beforeMessage === undefined && afterMessage !== undefined) {
      changes.push({ path, type: 'added', afterHash: sha256Json(afterMessage) })
      continue
    }
    if (beforeMessage !== undefined && afterMessage === undefined) {
      changes.push({ path, type: 'removed', beforeHash: sha256Json(beforeMessage) })
      continue
    }
    if (beforeMessage === undefined || afterMessage === undefined) continue
    for (const messageKey of [...new Set([...Object.keys(beforeMessage), ...Object.keys(afterMessage)])].sort()) {
      if ((beforeMessage as Record<string, unknown>)[messageKey] === (afterMessage as Record<string, unknown>)[messageKey]) {
        continue
      }
      changes.push({
        path: `${path}.${messageKey}`,
        type: changeType(messageKey in beforeMessage, messageKey in afterMessage),
        beforeHash: messageKey in beforeMessage ? sha256Json((beforeMessage as Record<string, unknown>)[messageKey]) : undefined,
        afterHash: messageKey in afterMessage ? sha256Json((afterMessage as Record<string, unknown>)[messageKey]) : undefined,
      })
    }
  }

  const beforeRequired = new Set(before.requiredVariables)
  const afterRequired = new Set(after.requiredVariables)
  if (!sameStringSet(beforeRequired, afterRequired)) {
    changes.push({
      path: 'requiredVariables',
      type: 'changed',
      before: [...beforeRequired].filter((item) => !afterRequired.has(item)).sort(),
      after: [...afterRequired].filter((item) => !beforeRequired.has(item)).sort(),
    })
  }
  diffRecord('metadata', before.metadata, after.metadata, changes)
  diffRecord('approval', approvalRecord(before.approval), approvalRecord(after.approval), changes)
  return {
    from: { id: before.id, version: before.version },
    to: { id: after.id, version: after.version },
    hasChanges: changes.length > 0,
    changes,
  }
}

export function validateSemanticVersion(version: string): boolean {
  if (parseSemver(version) === null) throw new Error(`invalid semantic version: ${version}`)
  return true
}

export function signPromptManifest(
  manifest: PromptManifest,
  secret: string | Buffer,
  keyId = 'local',
): PromptManifest {
  return {
    ...manifest,
    signature: {
      algorithm: PROMPT_MANIFEST_SIGNATURE_ALGORITHM,
      keyId,
      value: promptManifestSignatureValue(manifest, secret),
    },
  }
}

export function verifyPromptManifestSignature(manifest: PromptManifest, secret: string | Buffer): boolean {
  const signature = manifest.signature
  if (signature === undefined) return false
  if (signature.algorithm !== PROMPT_MANIFEST_SIGNATURE_ALGORITHM) return false
  return signature.value === promptManifestSignatureValue(manifest, secret)
}

export function promptManifestDigest(manifest: PromptManifest): string {
  return createHash('sha256').update(canonicalPromptManifest(manifest), 'utf8').digest('hex')
}

export function canonicalPromptManifest(manifest: PromptManifest): string {
  const unsigned = { ...manifest }
  delete unsigned.signature
  return JSON.stringify(canonicalize(unsigned))
}

function promptManifestSignatureValue(manifest: PromptManifest, secret: string | Buffer): string {
  return createHmac('sha256', secret).update(canonicalPromptManifest(manifest), 'utf8').digest('hex')
}

function cloneApproval(approval: PromptApprovalInit): PromptApprovalInit {
  const cloned: PromptApprovalInit = {
    status: approval.status,
    reviewers: [...(approval.reviewers ?? [])],
  }
  if (approval.approvedBy !== undefined && approval.approvedBy !== null) cloned.approvedBy = approval.approvedBy
  if (approval.approvedAt !== undefined && approval.approvedAt !== null) cloned.approvedAt = approval.approvedAt
  if (approval.reason !== undefined && approval.reason !== null) cloned.reason = approval.reason
  if (approval.metadata !== undefined && Object.keys(approval.metadata).length > 0) {
    cloned.metadata = { ...approval.metadata }
  }
  return cloned
}

const CONTENT_METADATA_KEYS = new Set([
  'content',
  'completion',
  'messages',
  'output',
  'prompt',
  'raw',
  'rawOutput',
  'renderedPrompt',
  'response',
  'text',
])

function normalizeTriage(init: EvalFailureTriageInit): EvalFailureTriage {
  const triage: EvalFailureTriage = {}
  if (init.category !== undefined && init.category !== null) triage.category = init.category
  if (init.severity !== undefined && init.severity !== null) triage.severity = init.severity
  if (init.owner !== undefined && init.owner !== null) triage.owner = init.owner
  if (init.action !== undefined && init.action !== null) triage.action = init.action
  if (init.notes !== undefined && init.notes !== null) triage.notes = init.notes
  if (init.metadata !== undefined && Object.keys(init.metadata).length > 0) {
    triage.metadata = sanitizeWorkflowMetadata(init.metadata)
  }
  return triage
}

function sanitizeWorkflowMetadata(data: Record<string, unknown>): Record<string, unknown> {
  const sanitized: Record<string, unknown> = {}
  for (const [recordKey, value] of Object.entries(data)) {
    if (CONTENT_METADATA_KEYS.has(recordKey)) {
      sanitized[`${recordKey}Hash`] = sha256Json(value)
    } else {
      sanitized[recordKey] = sanitizeWorkflowValue(value)
    }
  }
  return sanitized
}

function sanitizeWorkflowValue(value: unknown): unknown {
  if (isRecord(value)) return sanitizeWorkflowMetadata(value)
  if (Array.isArray(value)) return value.map((item) => sanitizeWorkflowValue(item))
  return value
}

function manifestIdentity(manifest: PromptManifest): Record<string, unknown> {
  const identity: Record<string, unknown> = {
    schemaVersion: manifest.schemaVersion,
    registryId: manifest.registryId,
    digest: promptManifestDigest(manifest),
  }
  if (manifest.signature !== undefined) {
    identity.signature = {
      algorithm: manifest.signature.algorithm,
      keyId: manifest.signature.keyId,
      value: manifest.signature.value,
    }
  }
  return identity
}

function approvalRecord(approval: PromptApprovalInit | null): Record<string, unknown> {
  return approval === null ? {} : cloneApproval(approval) as unknown as Record<string, unknown>
}

function diffRecord(
  prefix: string,
  before: Record<string, unknown>,
  after: Record<string, unknown>,
  changes: PromptDiffChange[],
): void {
  for (const recordKey of [...new Set([...Object.keys(before), ...Object.keys(after)])].sort()) {
    if (JSON.stringify(before[recordKey]) === JSON.stringify(after[recordKey])) continue
    const contentKey = CONTENT_METADATA_KEYS.has(recordKey)
    const change: PromptDiffChange = {
      path: `${prefix}.${recordKey}`,
      type: changeType(recordKey in before, recordKey in after),
    }
    if (contentKey) {
      if (recordKey in before) change.beforeHash = sha256Json(before[recordKey])
      if (recordKey in after) change.afterHash = sha256Json(after[recordKey])
    } else {
      if (recordKey in before) change.before = sanitizeWorkflowValue(before[recordKey])
      if (recordKey in after) change.after = sanitizeWorkflowValue(after[recordKey])
    }
    changes.push(change)
  }
}

function changeType(hasBefore: boolean, hasAfter: boolean): PromptDiffChangeType {
  if (hasBefore && hasAfter) return 'changed'
  return hasAfter ? 'added' : 'removed'
}

function sameStringSet(left: Set<string>, right: Set<string>): boolean {
  return left.size === right.size && [...left].every((item) => right.has(item))
}

function sha256Json(value: unknown): string {
  return createHash('sha256').update(JSON.stringify(canonicalize(value)), 'utf8').digest('hex')
}

function canonicalize(value: unknown): unknown {
  if (Array.isArray(value)) return value.map((item) => canonicalize(item))
  if (isRecord(value)) {
    return Object.fromEntries(
      Object.keys(value)
        .sort()
        .map((recordKey) => [recordKey, canonicalize(value[recordKey])]),
    )
  }
  return value
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

interface SemVersion {
  major: number
  minor: number
  patch: number
  prerelease: string | null
}

function parseSemver(version: string): SemVersion | null {
  const match = version.match(SEMVER)
  if (match === null) return null
  return {
    major: Number(match[1]),
    minor: Number(match[2]),
    patch: Number(match[3]),
    prerelease: match[4] ?? null,
  }
}

function compareVersionStrings(left: string, right: string): number {
  const leftParsed = parseSemver(left)
  const rightParsed = parseSemver(right)
  if (leftParsed === null || rightParsed === null) return left.localeCompare(right)
  return compareSemver(leftParsed, rightParsed)
}

function compareSemver(left: SemVersion, right: SemVersion): number {
  for (const keyName of ['major', 'minor', 'patch'] as const) {
    if (left[keyName] !== right[keyName]) return left[keyName] - right[keyName]
  }
  if (left.prerelease === right.prerelease) return 0
  if (left.prerelease === null) return 1
  if (right.prerelease === null) return -1
  return left.prerelease.localeCompare(right.prerelease)
}

function matchesSemverSelector(version: string, selector: string): boolean {
  const parsed = parseSemver(version)
  if (parsed === null) return false
  if (selector === '*' || selector === 'latest') return true
  if (selector.startsWith('^')) {
    const base = parseSemver(selector.slice(1))
    if (base === null || compareSemver(parsed, base) < 0) return false
    if (base.major > 0) return parsed.major === base.major
    if (base.minor > 0) return parsed.major === 0 && parsed.minor === base.minor
    return parsed.major === base.major && parsed.minor === base.minor && parsed.patch === base.patch
  }
  if (selector.startsWith('~')) {
    const base = parseSemver(selector.slice(1))
    return base !== null
      && compareSemver(parsed, base) >= 0
      && parsed.major === base.major
      && parsed.minor === base.minor
  }
  const constraints = selector.split(/\s+/).filter((item) => item.length > 0)
  return constraints.length > 0 && constraints.every((constraint) => matchesConstraint(parsed, constraint))
}

function matchesConstraint(version: SemVersion, constraint: string): boolean {
  for (const operator of ['>=', '<=', '>', '<', '='] as const) {
    if (!constraint.startsWith(operator)) continue
    const base = parseSemver(constraint.slice(operator.length))
    if (base === null) return false
    const cmp = compareSemver(version, base)
    if (operator === '>=') return cmp >= 0
    if (operator === '<=') return cmp <= 0
    if (operator === '>') return cmp > 0
    if (operator === '<') return cmp < 0
    return cmp === 0
  }
  const base = parseSemver(constraint)
  return base !== null && compareSemver(version, base) === 0
}
