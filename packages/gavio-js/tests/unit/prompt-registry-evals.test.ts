import { describe, it, expect } from 'vitest'
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  ClassifierJudge,
  ClassifierJudgeConfig,
  ClassifierJudgeResponse,
  CriteriaJudge,
  CriteriaJudgeConfig,
  CriteriaJudgeRequest,
  CriteriaJudgeResponse,
  EvalSuite,
  JudgeRequest,
  JudgeUnavailableError,
  PromptRegistry,
  PromptTemplate,
  buildPromptReleaseBundle,
  diffPromptTemplates,
  evaluatePromptWorkflow,
  promptEvalLinksFromManifest,
  signPromptManifest,
  verifyPromptManifestSignature,
} from '../../src/prompts/index.js'
import { runEvalFile } from '../../src/prompts/runner.js'
import type { JudgeAdapter } from '../../src/prompts/index.js'
import type { CriteriaJudgeAdapter } from '../../src/prompts/index.js'
import type { PromptManifest } from '../../src/prompts/index.js'

interface Vector {
  contentKeys: string[]
  templates: Array<{
    id: string
    version: string
    messages: Array<{ role: string; content: string }>
    requiredVariables: string[]
    variables: Record<string, unknown>
    expectedMessages: Array<{ role: string; content: string }>
    expectedLineage: {
      templateId: string
      templateVersion: string
      variables: Record<string, unknown>
      ragChunks: unknown[]
    }
    missingVariables: string[]
  }>
  suite: {
    id: string
    cases: Array<{
      id: string
      templateId: string
      variables: Record<string, unknown>
      mockOutput: string
      assertions: Array<{ type: 'contains' | 'not_contains'; value: string }>
      expected: { passed: boolean; score: number }
    }>
    expectedReport: {
      suiteId: string
      totalCases: number
      passedCases: number
      failedCases: number
      score: number
    }
  }
}

interface RegistryV2Vector {
  registryId: string
  metadata: Record<string, unknown>
  signatureSecret: string
  manifest: PromptManifest
  expected: {
    latestVersion: string
    caretVersion: string
    tildeVersion: string
    rangeVersion: string
    renderedMessage: string
    diffPaths: string[]
    contentKeys: string[]
  }
}

interface WorkflowVector {
  contentKeys: string[]
  manifest: PromptManifest
  suite: Vector['suite']
  expected: {
    promptId: string
    promptVersion: string
    fromVersion: string
    suiteId: string
    score: number
    baselineScore: number
    scoreDelta: number
    failedCases: string[]
    triage: {
      category: string
      severity: string
      owner: string
      action: string
    }
  }
}

interface ClassifierJudgeVector {
  schemaVersion: string
  request: {
    templateId: string
    templateVersion: string
    messages: Array<{ role: string; content: string }>
    criteria: string
    response: string
  }
  cases: Array<{
    id: string
    config: {
      type: 'classifier'
      criteria: string
      confidenceThreshold: number
      onLowConfidence: 'escalate' | 'fail' | 'pass_with_flag'
      onUnavailable: 'fail' | 'pass_with_flag'
      onEscalationExhausted: 'fail' | 'pass_with_flag'
    }
    adapterResults: Array<{
      name: string
      unavailable?: boolean
      response?: { schemaVersion: string; label: 'pass' | 'fail'; confidence: number }
    }>
    expected: Record<string, unknown>
  }>
}

interface CriteriaJudgeVector {
  schemaVersion: string
  request: {
    caseId: string
    templateId: string
    templateVersion: string
    messages: Array<{ role: string; content: string }>
    criteria: Array<{ id: string; text: string }>
    response: string
  }
  cases: Array<{
    id: string
    adapterResults: Array<{
      name: string
      unavailable?: boolean
      response?: {
        schemaVersion: 'gavio.criteria-judge-response.v1'
        results: Array<{ criterionId: string; verdict: 'pass' | 'fail'; reason: string }>
      }
    }>
    expected?: Record<string, unknown>
    expectedError?: string
  }>
}

const url = new URL('../../../../test-vectors/prompts/registry-evals.json', import.meta.url)
const vectors = JSON.parse(readFileSync(fileURLToPath(url), 'utf8')) as Vector
const v2Url = new URL('../../../../test-vectors/prompts/registry-v2.json', import.meta.url)
const v2 = JSON.parse(readFileSync(fileURLToPath(v2Url), 'utf8')) as RegistryV2Vector
const workflowUrl = new URL('../../../../test-vectors/prompts/workflow.json', import.meta.url)
const workflow = JSON.parse(readFileSync(fileURLToPath(workflowUrl), 'utf8')) as WorkflowVector
const classifierUrl = new URL('../../../../test-vectors/prompts/classifier-judge.json', import.meta.url)
const classifierVectors = JSON.parse(readFileSync(fileURLToPath(classifierUrl), 'utf8')) as ClassifierJudgeVector
const criteriaUrl = new URL('../../../../test-vectors/prompts/criteria-judge.json', import.meta.url)
const criteriaVectors = JSON.parse(readFileSync(fileURLToPath(criteriaUrl), 'utf8')) as CriteriaJudgeVector
const trajectoryUrl = new URL(
  '../../../../test-vectors/prompts/trajectory-assertions.json',
  import.meta.url,
)
const trajectoryVectors = JSON.parse(readFileSync(fileURLToPath(trajectoryUrl), 'utf8')) as {
  contentKeys: string[]
  suite: {
    expectedReport: {
      suiteId: string
      totalCases: number
      passedCases: number
      failedCases: number
      score: number
    }
    cases: Array<{ mockCompletion: { output: string }; expected: { passed: boolean; score: number } }>
  }
}

function expectWorkflowContentSafe(serialized: string): void {
  for (const content of workflow.contentKeys) {
    if (content === 'output' || content === 'renderedPrompt') {
      expect(serialized).not.toContain(`"${content}"`)
    } else {
      expect(serialized).not.toContain(content)
    }
  }
}

describe('Prompt Registry vectors', () => {
  it('renders templates and keeps lineage metadata-only', () => {
    const templateVector = vectors.templates[0]!
    const registry = new PromptRegistry([new PromptTemplate(templateVector)])

    const rendered = registry.render(templateVector.id, templateVector.variables)

    expect(rendered.messages).toEqual(templateVector.expectedMessages)
    expect(rendered.lineage.toJSON()).toEqual(templateVector.expectedLineage)
    expect(rendered.lineage.toJSON()).not.toHaveProperty('renderedPrompt')
  })

  it('reports missing required variables', () => {
    const templateVector = vectors.templates[0]!
    const registry = new PromptRegistry([templateVector])
    const variables = Object.fromEntries(
      Object.entries(templateVector.variables).filter(([key]) => !templateVector.missingVariables.includes(key)),
    )

    expect(() => registry.render(templateVector.id, variables)).toThrow(/topic/)
  })
})

describe('Prompt eval workflow vectors', () => {
  it('links prompt versions to eval gates and keeps triage metadata safe', async () => {
    const registry = PromptRegistry.fromManifest(workflow.manifest)
    const suite = new EvalSuite(workflow.suite)
    const outputs = new Map(workflow.suite.cases.map((testCase) => [testCase.id, testCase.mockOutput]))

    const report = await suite.run(registry, (_prompt, testCase) => outputs.get(testCase.id) ?? '')
    const links = promptEvalLinksFromManifest(workflow.manifest)
    const result = evaluatePromptWorkflow(report, links)

    expect(result.passed).toBe(false)
    expect(result.gates).toHaveLength(1)
    expect(result.gates[0]!.promptId).toBe(workflow.expected.promptId)
    expect(result.gates[0]!.promptVersion).toBe(workflow.expected.promptVersion)
    expect(result.gates[0]!.score).toBe(workflow.expected.score)
    expect(result.gates[0]!.baselineScore).toBe(workflow.expected.baselineScore)
    expect(result.gates[0]!.scoreDelta).toBe(workflow.expected.scoreDelta)
    expect(result.gates[0]!.failedCases).toEqual(workflow.expected.failedCases)
    const failed = report.cases.find((testCase) => testCase.id === 'refund-leak')
    expect(failed?.triage?.category).toBe(workflow.expected.triage.category)
    expect(failed?.triage?.severity).toBe(workflow.expected.triage.severity)
    expect(failed?.triage?.metadata).toHaveProperty('outputHash')
    expect(failed?.triage?.metadata).not.toHaveProperty('output')
    expect(report.cases.find((testCase) => testCase.id === 'refund-safe')).not.toHaveProperty('triage')

    const serialized = JSON.stringify({ report, result })
    expectWorkflowContentSafe(serialized)
  })

  it('builds metadata-safe prompt release bundles with linked eval evidence', async () => {
    const registry = PromptRegistry.fromManifest(workflow.manifest)
    const suite = new EvalSuite(workflow.suite)
    const outputs = new Map(workflow.suite.cases.map((testCase) => [testCase.id, testCase.mockOutput]))
    const report = await suite.run(registry, (_prompt, testCase) => outputs.get(testCase.id) ?? '')

    const bundle = buildPromptReleaseBundle({
      manifest: workflow.manifest,
      promptId: workflow.expected.promptId,
      promptVersion: workflow.expected.promptVersion,
      fromVersion: workflow.expected.fromVersion,
      reports: [report],
      generatedAt: '2026-07-12T12:00:00Z',
    })

    expect(bundle.schemaVersion).toBe('gavio.prompt-release-bundle.v1')
    expect(bundle.prompt).toEqual({
      id: workflow.expected.promptId,
      version: workflow.expected.promptVersion,
    })
    expect(String(bundle.manifest.digest)).toMatch(/^[a-f0-9]{64}$/)
    expect(bundle.passed).toBe(false)
    expect(bundle.gates[0]!.failedCases).toEqual(workflow.expected.failedCases)
    expect(bundle.promptDiff?.hasChanges).toBe(true)
    const serialized = JSON.stringify(bundle)
    expectWorkflowContentSafe(serialized)
  })
})

describe('EvalSuite vectors', () => {
  it('runs shared eval cases without storing raw output', async () => {
    const registry = new PromptRegistry(vectors.templates)
    const suite = new EvalSuite(vectors.suite)
    const outputs = new Map(vectors.suite.cases.map((testCase) => [testCase.id, testCase.mockOutput]))

    const report = await suite.run(registry, (_prompt, testCase) => outputs.get(testCase.id) ?? '')

    expect(report.suiteId).toBe(vectors.suite.expectedReport.suiteId)
    expect(report.totalCases).toBe(vectors.suite.expectedReport.totalCases)
    expect(report.passedCases).toBe(vectors.suite.expectedReport.passedCases)
    expect(report.failedCases).toBe(vectors.suite.expectedReport.failedCases)
    expect(report.score).toBe(vectors.suite.expectedReport.score)
    for (const [idx, result] of report.cases.entries()) {
      expect(result.passed).toBe(vectors.suite.cases[idx]!.expected.passed)
      expect(result.score).toBe(vectors.suite.cases[idx]!.expected.score)
      expect(result.outputHash).toMatch(/^[a-f0-9]{64}$/)
    }
    const serialized = JSON.stringify(report)
    for (const contentKey of vectors.contentKeys) expect(serialized).not.toContain(`"${contentKey}"`)
    for (const testCase of vectors.suite.cases) expect(serialized).not.toContain(testCase.mockOutput)
  })

  it('gates shared trajectory cases on Tool Runtime replay records', async () => {
    const run = await runEvalFile(fileURLToPath(trajectoryUrl))
    const expected = trajectoryVectors.suite.expectedReport
    const report = run.report

    expect(run.passed).toBe(false)
    expect(report.suiteId).toBe(expected.suiteId)
    expect(report.totalCases).toBe(expected.totalCases)
    expect(report.passedCases).toBe(expected.passedCases)
    expect(report.failedCases).toBe(expected.failedCases)
    expect(report.score).toBe(expected.score)
    for (const [idx, result] of report.cases.entries()) {
      expect(result.passed).toBe(trajectoryVectors.suite.cases[idx]!.expected.passed)
      expect(result.score).toBe(trajectoryVectors.suite.cases[idx]!.expected.score)
    }

    const serialized = JSON.stringify(run.toJSON())
    for (const contentKey of trajectoryVectors.contentKeys) {
      expect(serialized).not.toContain(`"${contentKey}"`)
    }
    for (const testCase of trajectoryVectors.suite.cases) {
      expect(serialized).not.toContain(testCase.mockCompletion.output)
    }
  })
})

describe('Classifier judge vectors', () => {
  it('uses shared threshold, escalation, and unavailable-backend behavior', async () => {
    const rawRequest = classifierVectors.request
    for (const vector of classifierVectors.cases) {
      const request = new JudgeRequest({
        caseId: vector.id,
        templateId: rawRequest.templateId,
        templateVersion: rawRequest.templateVersion,
        messages: rawRequest.messages,
        criteria: rawRequest.criteria,
        response: rawRequest.response,
      })
      expect(request.toJSON()).toMatchObject({
        schemaVersion: 'gavio.classifier-judge-request.v1',
        labels: ['pass', 'fail'],
      })
      expect(new ClassifierJudgeConfig(vector.config).toJSON()).toEqual(vector.config)
      const responseVector = vector.adapterResults.find((step) => step.response)?.response
      if (responseVector !== undefined) {
        expect(new ClassifierJudgeResponse(responseVector).toJSON()).toEqual(responseVector)
      }
      const adapters: JudgeAdapter[] = vector.adapterResults.map((item) => ({
        name: item.name,
        async judge() {
          if (item.unavailable) throw new JudgeUnavailableError('fixture unavailable')
          return new ClassifierJudgeResponse(item.response!)
        },
      }))

      const result = await new ClassifierJudge(adapters).evaluate(
        request,
        new ClassifierJudgeConfig(vector.config),
      )

      expect(result).toEqual(vector.expected)
      const serialized = JSON.stringify(result)
      expect(serialized).not.toContain(rawRequest.criteria)
      expect(serialized).not.toContain(rawRequest.response)
      expect(serialized).not.toContain(rawRequest.messages[0]!.content)
    }
  })

  it('does not call judges for deterministic cases and keeps judge reports metadata-only', async () => {
    const registry = new PromptRegistry(vectors.templates)
    let calls = 0
    const adapter: JudgeAdapter = {
      name: 'counting',
      async judge() {
        calls += 1
        return new ClassifierJudgeResponse({ label: 'pass', confidence: 1 })
      },
    }
    const deterministic = new EvalSuite(vectors.suite)
    await deterministic.run(
      registry,
      (_prompt, testCase) => vectors.suite.cases.find((item) => item.id === testCase.id)?.mockOutput ?? '',
      { judge: new ClassifierJudge([adapter]) },
    )
    expect(calls).toBe(0)

    const rawRequest = classifierVectors.request
    const report = await new EvalSuite({
      id: 'semantic',
      cases: [{
        id: 'semantic-refund',
        templateId: vectors.templates[0]!.id,
        templateVersion: vectors.templates[0]!.version,
        variables: vectors.templates[0]!.variables,
        assertions: [],
        judge: {
          type: 'classifier',
          criteria: rawRequest.criteria,
          confidenceThreshold: 0.8,
          onLowConfidence: 'fail',
          onUnavailable: 'fail',
          onEscalationExhausted: 'fail',
        },
      }],
    }).run(
      registry,
      () => rawRequest.response,
      { judge: new ClassifierJudge([adapter]) },
    )
    const serialized = JSON.stringify(report)
    expect(calls).toBe(1)
    expect(report.cases[0]!.passed).toBe(true)
    expect(report.cases[0]!.score).toBe(1)
    expect(report.cases[0]!.judge).toBeDefined()
    expect(serialized).not.toContain(rawRequest.criteria)
    expect(serialized).not.toContain(rawRequest.response)
    expect(serialized).not.toContain(rawRequest.messages[0]!.content)
  })
})

describe('Criteria judge vectors', () => {
  it('uses shared per-criterion results, validation, and unavailable fallback cases', async () => {
    const rawRequest = criteriaVectors.request
    const config = new CriteriaJudgeConfig({ type: 'criteria', criteria: rawRequest.criteria })
    const request = new CriteriaJudgeRequest({
      caseId: rawRequest.caseId,
      templateId: rawRequest.templateId,
      templateVersion: rawRequest.templateVersion,
      messages: rawRequest.messages,
      criteria: config.criteria,
      response: rawRequest.response,
    })
    expect(request.toJSON()).toMatchObject({ schemaVersion: 'gavio.criteria-judge-request.v1' })

    for (const vector of criteriaVectors.cases) {
      const adapters: CriteriaJudgeAdapter[] = vector.adapterResults.map((item) => ({
        name: item.name,
        judge: async () => {
          if (item.unavailable) throw new JudgeUnavailableError('fixture unavailable')
          return CriteriaJudgeResponse.from(item.response!)
        },
      }))
      const judge = new CriteriaJudge(adapters)
      if (vector.expectedError !== undefined) {
        await expect(judge.evaluate(request, config)).rejects.toThrow(vector.expectedError)
        continue
      }

      const result = await judge.evaluate(request, config)
      expect(result).toEqual(vector.expected)
      const serialized = JSON.stringify(result)
      expect(serialized).not.toContain(rawRequest.response)
      expect(serialized).not.toContain(rawRequest.messages[0]!.content)
      for (const criterion of rawRequest.criteria) expect(serialized).not.toContain(criterion.text)
    }
  })

  it('scores each criterion and runs criteria cases from a file-backed suite', async () => {
    const rawRequest = criteriaVectors.request
    const config = new CriteriaJudgeConfig({ type: 'criteria', criteria: rawRequest.criteria })
    const mixedResponse = {
      schemaVersion: 'gavio.criteria-judge-response.v1' as const,
      results: [
        { criterionId: 'refund-policy', verdict: 'pass' as const, reason: 'Explains the outcome.' },
        { criterionId: 'next-step', verdict: 'fail' as const, reason: 'No next step is offered.' },
      ],
    }
    const adapter: CriteriaJudgeAdapter = {
      name: 'mixed',
      async judge() { return CriteriaJudgeResponse.from(mixedResponse) },
    }
    const dir = mkdtempSync(join(tmpdir(), 'gavio-criteria-'))
    const suitePath = join(dir, 'suite.json')
    writeFileSync(suitePath, JSON.stringify({
      id: 'criteria-suite',
      templates: [vectors.templates[0]],
      cases: [{
        id: 'criteria-case',
        templateId: vectors.templates[0]!.id,
        templateVersion: vectors.templates[0]!.version,
        variables: vectors.templates[0]!.variables,
        mockOutput: rawRequest.response,
        assertions: [],
        judge: config.toJSON(),
      }],
    }), 'utf8')

    const run = await runEvalFile(suitePath, { criteriaJudge: new CriteriaJudge([adapter]) })
    const result = run.report.cases[0]!
    const serialized = JSON.stringify(run.toJSON())
    expect(result.passed).toBe(false)
    expect(result.score).toBe(0.5)
    expect(result.criteriaJudge?.results[1]?.verdict).toBe('fail')
    expect(serialized).not.toContain(rawRequest.response)
    expect(serialized).not.toContain(rawRequest.messages[0]!.content)
    for (const criterion of rawRequest.criteria) expect(serialized).not.toContain(criterion.text)
  })
})

describe('Task judge vectors', () => {
  it('links TaskRecords and reports task success by suite and prompt version', async () => {
    const vectorPath = fileURLToPath(new URL(
      '../../../../test-vectors/prompts/task-judge.json',
      import.meta.url,
    ))
    const vectors = JSON.parse(readFileSync(vectorPath, 'utf8')) as {
      expectedReport: {
        totalCases: number
        passedCases: number
        taskJudgeCount: number
        taskSuccessCount: number
        taskSuccessRate: number
      }
      judgeResponses: Record<string, {
        schemaVersion: 'gavio.criteria-judge-response.v1'
        results: Array<{ criterionId: string; verdict: 'pass' | 'fail'; reason: string }>
      }>
    }
    const requests: string[] = []
    const adapter: CriteriaJudgeAdapter = {
      name: 'task-fixture',
      async judge(request) {
        const rootRunId = request.taskRecord?.rootRunId
        if (typeof rootRunId !== 'string') throw new Error('task judge request omitted its TaskRecord')
        requests.push(rootRunId)
        return CriteriaJudgeResponse.from(vectors.judgeResponses[request.caseId]!)
      },
    }
    const run = await runEvalFile(vectorPath, { criteriaJudge: new CriteriaJudge([adapter]) })
    const report = run.report
    const serialized = JSON.stringify(run.toJSON())

    expect(report.totalCases).toBe(vectors.expectedReport.totalCases)
    expect(report.passedCases).toBe(vectors.expectedReport.passedCases)
    expect(report.taskJudgeCount).toBe(vectors.expectedReport.taskJudgeCount)
    expect(report.taskSuccessCount).toBe(vectors.expectedReport.taskSuccessCount)
    expect(report.taskSuccessRate).toBe(vectors.expectedReport.taskSuccessRate)
    expect(requests).toEqual(['root-run-pass', 'root-run-fail'])
    expect(report.cases[0]!.taskJudge?.passed).toBe(true)
    expect(report.cases[0]!.taskJudge?.taskRecordRootRunId).toBe('root-run-pass')
    expect(report.cases[1]!.taskJudge?.passed).toBe(false)
    expect(report.cases[2]!.taskJudge?.reason).toBe('task_record_missing')
    expect(report.cases[3]!.taskJudge?.reason).toBe('task_record_invalid')
    expect(run.workflow?.gates.map((gate) => [
      gate.taskJudgeCount,
      gate.taskSuccessCount,
      gate.taskSuccessRate,
    ])).toEqual([[2, 1, 0.5], [2, 0, 0]])
    for (const privateValue of [
      'PRIVATE TASK OUTPUT',
      'trace-private-pass',
      'agent-private-pass',
      'session-private-pass',
      'private_tool_pass',
      'private_tool_fail',
    ]) expect(serialized).not.toContain(privateValue)
    expect(serialized).toContain('[redacted]')
  })
})

describe('Prompt Registry v2 vectors', () => {
  it('loads signed manifest files and resolves semantic version selectors', () => {
    const dir = mkdtempSync(join(tmpdir(), 'gavio-prompts-'))
    const manifestPath = join(dir, 'prompts.json')
    writeFileSync(manifestPath, JSON.stringify(v2.manifest), 'utf8')

    expect(verifyPromptManifestSignature(v2.manifest, v2.signatureSecret)).toBe(true)

    const registry = PromptRegistry.fromFile(manifestPath, { verifySecret: v2.signatureSecret })

    expect(registry.get('support.reply').version).toBe(v2.expected.latestVersion)
    expect(registry.get('support.reply', '^1.0.0').version).toBe(v2.expected.caretVersion)
    expect(registry.get('support.reply', '~1.1.0').version).toBe(v2.expected.tildeVersion)
    expect(registry.get('support.reply', '>=1.0.0 <2.0.0').version).toBe(v2.expected.rangeVersion)
    expect(registry.get('support.reply').approval?.status).toBe('pending')

    const rendered = registry.render('support.reply', {
      customerName: 'Avery',
      topic: 'refund status',
      orderId: 'A-100',
    })
    expect(rendered.messages.at(-1)?.content).toBe(v2.expected.renderedMessage)

    const roundTrip = registry.toManifest({
      registryId: v2.registryId,
      metadata: v2.metadata,
      signSecret: v2.signatureSecret,
      keyId: v2.manifest.signature?.keyId,
    })
    expect(roundTrip.signature?.value).toBe(v2.manifest.signature?.value)
  })

  it('reports metadata-safe prompt diffs', () => {
    const templates = v2.manifest.templates.map((template) => new PromptTemplate(template))

    const diff = diffPromptTemplates(templates[0]!, templates[1]!)

    expect(diff.changes.map((change) => change.path)).toEqual(v2.expected.diffPaths)
    expect(diff.changes
      .filter((change) => change.path.startsWith('messages['))
      .every((change) => change.beforeHash !== undefined || change.afterHash !== undefined)).toBe(true)
    const serialized = JSON.stringify(diff)
    for (const content of v2.expected.contentKeys) expect(serialized).not.toContain(content)
  })

  it('rejects invalid semver manifests and signs deterministically', () => {
    const badManifest: PromptManifest = {
      ...v2.manifest,
      templates: [{ ...v2.manifest.templates[0]!, version: '2026-07-12' }],
    }

    expect(() => PromptRegistry.fromManifest(badManifest, { validateSemver: true })).toThrow(/semantic version/)

    const unsigned = { ...v2.manifest }
    delete unsigned.signature
    const signed = signPromptManifest(unsigned, v2.signatureSecret, v2.manifest.signature?.keyId)

    expect(signed.signature).toEqual(v2.manifest.signature)
  })
})
