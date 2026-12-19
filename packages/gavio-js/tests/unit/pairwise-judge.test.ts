import { describe, it, expect } from 'vitest'
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

import {
  EvalSuite,
  JudgeUnavailableError,
  PairwiseJudge,
  PairwiseJudgeConfig,
  PairwiseJudgeResponse,
  PromptRegistry,
  PromptTemplate,
  evaluatePromptVersionGate,
  resolvePairwiseWinner,
} from '../../src/prompts/index.js'
import { runEvalFile } from '../../src/prompts/runner.js'
import type { PairwiseJudgeRequest } from '../../src/prompts/index.js'

const vectorUrl = new URL('../../../../test-vectors/prompts/pairwise-judge.json', import.meta.url)
const vectors = JSON.parse(readFileSync(fileURLToPath(vectorUrl), 'utf8')) as {
  cases: Array<{
    id: string
    candidateOrder: 'first' | 'second'
    preference: 'first' | 'second' | 'tie'
    expectedWinner: 'candidate' | 'baseline' | 'tie'
    expectedPassed: boolean
  }>
}

function templates(): PromptTemplate[] {
  return [
    new PromptTemplate({ id: 'support-answer', version: '1.0.0', messages: [{ role: 'user', content: '{{question}}' }] }),
    new PromptTemplate({ id: 'support-answer', version: '2.0.0', messages: [{ role: 'user', content: '{{question}}' }] }),
  ]
}

function pairCase() {
  return {
    id: 'pairwise-case',
    templateId: 'support-answer',
    templateVersion: '2.0.0',
    variables: { question: 'How do I reset my password?' },
    assertions: [],
    judge: { type: 'pairwise' as const, criteria: 'Prefer a correct and helpful answer.' },
  }
}

describe('pairwise judge', () => {
  it('maps all shared preference vectors to candidate-relative outcomes', () => {
    for (const vector of vectors.cases) {
      const winner = resolvePairwiseWinner(vector.preference, vector.candidateOrder)
      expect(winner).toBe(vector.expectedWinner)
      expect(winner === 'candidate' || winner === 'tie').toBe(vector.expectedPassed)
    }
  })

  it.each([true, false])('randomizes response order and hides candidate labels (candidate first: %s)', async (candidateFirst) => {
    const observed: PairwiseJudgeRequest[] = []
    const adapter = {
      name: 'fixture',
      async judge(request: PairwiseJudgeRequest) {
        observed.push(request)
        return new PairwiseJudgeResponse({ schemaVersion: 'gavio.pairwise-judge-response.v1', preference: 'first' })
      },
    }
    const result = await new PairwiseJudge([adapter], () => candidateFirst).evaluate({
      caseId: 'case',
      templateId: 'prompt',
      messages: [],
      config: new PairwiseJudgeConfig({ criteria: 'Prefer a helpful response.' }),
      candidateResponse: 'candidate secret',
      baselineResponse: 'baseline secret',
      candidateVersion: '2.0.0',
      baselineVersion: '1.0.0',
    })
    expect(observed[0]?.firstResponse).toBe(candidateFirst ? 'candidate secret' : 'baseline secret')
    expect(result.winner).toBe(candidateFirst ? 'candidate' : 'baseline')
    expect(result.candidateOrder).toBe(candidateFirst ? 'first' : 'second')
    expect(JSON.stringify(result)).not.toContain('candidate secret')
    expect(JSON.stringify(result)).not.toContain('baseline secret')
  })

  it('falls back only for unavailable adapters and fails closed if none work', async () => {
    const offline = {
      name: 'offline',
      async judge(_request: PairwiseJudgeRequest) {
        throw new JudgeUnavailableError()
      },
    }
    const fallback = {
      name: 'fallback',
      async judge(_request: PairwiseJudgeRequest) {
        return new PairwiseJudgeResponse({ schemaVersion: 'gavio.pairwise-judge-response.v1', preference: 'tie' })
      },
    }
    const options = {
      caseId: 'case',
      templateId: 'prompt',
      messages: [],
      config: new PairwiseJudgeConfig({ criteria: 'Compare quality.' }),
      candidateResponse: 'candidate',
      baselineResponse: 'baseline',
      candidateVersion: '2.0.0',
      baselineVersion: '1.0.0',
    }
    const result = await new PairwiseJudge([offline, fallback], () => true).evaluate(options)
    expect(result.passed).toBe(true)
    expect(result.attempts).toBe(2)
    expect(result.flags).toEqual(['judge_unavailable'])
    const unavailable = await new PairwiseJudge([], () => false).evaluate(options)
    expect(unavailable.winner).toBeNull()
    expect(unavailable.passed).toBe(false)
    expect(unavailable.availability).toBe('unavailable')
  })

  it('compares the immediate prior version and contributes to the prompt gate', async () => {
    const registry = new PromptRegistry(templates())
    const suite = new EvalSuite({ id: 'pairwise-suite', cases: [pairCase()] })
    const completed: string[] = []
    const adapter = {
      name: 'fixture',
      async judge(request: PairwiseJudgeRequest) {
        return new PairwiseJudgeResponse({
          schemaVersion: 'gavio.pairwise-judge-response.v1',
          preference: request.firstResponse === 'candidate answer' ? 'first' : 'second',
        })
      },
    }
    const report = await suite.run(
      registry,
      (prompt) => {
        const version = prompt.lineage.templateVersion!
        completed.push(version)
        return version === '2.0.0' ? 'candidate answer' : 'baseline answer'
      },
      { pairwiseJudge: new PairwiseJudge([adapter], () => true) },
    )
    expect(completed).toEqual(['2.0.0', '1.0.0'])
    expect(report.cases[0]?.pairwiseJudge?.baselineVersion).toBe('1.0.0')
    expect(report.score).toBe(1)
    expect(evaluatePromptVersionGate(report, {
      promptId: 'support-answer',
      promptVersion: '2.0.0',
      suiteId: 'pairwise-suite',
    }).passed).toBe(true)

    await expect(new EvalSuite({ id: 'single', cases: [pairCase()] }).run(
      new PromptRegistry([templates()[1]!]),
      () => 'candidate',
      { pairwiseJudge: new PairwiseJudge([adapter], () => true) },
    )).rejects.toThrow('requires a previous registered prompt version')
  })

  it('runs pairwise fixtures from files and includes metadata in the workflow gate', async () => {
    const dir = mkdtempSync(join(tmpdir(), 'gavio-pairwise-'))
    const file = join(dir, 'suite.json')
    writeFileSync(file, JSON.stringify({
      id: 'pairwise-suite',
      templates: templates().map((template) => ({
        id: template.id,
        version: template.version,
        messages: template.messages,
      })),
      cases: [pairCase()],
      outputs: { 'pairwise-case': { candidate: 'candidate answer', baseline: 'baseline answer' } },
      promptEvalLinks: [{ promptId: 'support-answer', promptVersion: '2.0.0', suiteId: 'pairwise-suite' }],
    }))
    const adapter = {
      name: 'fixture',
      async judge(request: PairwiseJudgeRequest) {
        return new PairwiseJudgeResponse({
          schemaVersion: 'gavio.pairwise-judge-response.v1',
          preference: request.firstResponse === 'candidate answer' ? 'first' : 'second',
        })
      },
    }
    const result = await runEvalFile(file, { pairwiseJudge: new PairwiseJudge([adapter], () => true) })
    expect(result.report.score).toBe(1)
    expect(result.workflow?.passed).toBe(true)
    expect(JSON.stringify(result)).not.toContain('candidate answer')
    expect(JSON.stringify(result)).not.toContain('baseline answer')
  })
})
