import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

import {
  ClassifierJudge,
  ClassifierJudgeBatchResponse,
  ClassifierJudgeBatchResult,
  ClassifierJudgeConfig,
  ClassifierJudgeResponse,
  EvalSuite,
  InMemoryClassifierJudgeCache,
  JudgeUnavailableError,
  JudgeRequest,
  PromptRegistry,
} from '../../src/prompts/index.js'
import type {
  BatchJudgeAdapter,
  ClassifierJudgeBatchResponseInit,
  ClassifierJudgeCache,
  ClassifierJudgeResult,
  JudgeAdapter,
  PromptTemplateInit,
} from '../../src/prompts/index.js'

const batchVector = JSON.parse(readFileSync(
  new URL('../../../../test-vectors/prompts/classifier-judge-batch.json', import.meta.url),
  'utf8',
)) as {
  requestCaseIds: string[]
  response: ClassifierJudgeBatchResponseInit
}
const registryVector = JSON.parse(readFileSync(
  new URL('../../../../test-vectors/prompts/registry-evals.json', import.meta.url),
  'utf8',
)) as { templates: PromptTemplateInit[] }
const cacheKeyVector = JSON.parse(readFileSync(
  new URL('../../../../test-vectors/prompts/classifier-judge-cache-key.json', import.meta.url),
  'utf8',
)) as {
  input: {
    adapterNames: string[]
    caseId: string
    templateId: string
    templateVersion: string
    messages: Array<{ role: 'system' | 'user'; content: string }>
    response: string
    criteria: string
    rubricVersion: string
    policy: {
      confidenceThreshold: number
      onLowConfidence: 'escalate' | 'fail' | 'pass_with_flag'
      onUnavailable: 'fail' | 'pass_with_flag'
      onEscalationExhausted: 'fail' | 'pass_with_flag'
    }
  }
  expectedCacheKey: string
}

const requestFor = (caseId: string) => ({
  caseId,
  templateId: 'support.reply',
  templateVersion: '2026-07-12',
  messages: [{ role: 'user' as const, content: 'fixture prompt' }],
  criteria: 'fixture criteria',
  response: `answer for ${caseId}`,
})

const config = () => new ClassifierJudgeConfig({ criteria: 'fixture criteria', confidenceThreshold: 0.8 })

describe('Classifier judge batching', () => {
  it('maps out-of-order batch responses by case ID with one adapter call', async () => {
    const response = new ClassifierJudgeBatchResponse(batchVector.response)
    expect(response.toJSON()).toEqual(batchVector.response)
    const seen: string[][] = []
    const adapter: BatchJudgeAdapter = {
      name: 'batch',
      async judgeBatch(requests) {
        seen.push(requests.map((request) => request.caseId))
        return response
      },
    }

    const results = await new ClassifierJudge([adapter]).evaluateBatch(
      batchVector.requestCaseIds.map((caseId) => new JudgeRequest(requestFor(caseId))),
      [config(), config()],
    )

    expect(seen).toEqual([batchVector.requestCaseIds])
    expect(results.map((result) => result.label)).toEqual(['pass', 'fail'])
    expect(results.map((result) => result.passed)).toEqual([true, false])
  })

  it.each(['missing', 'duplicate', 'unknown', 'unavailable'] as const)(
    'falls back safely for %s batch failures',
    async (kind) => {
      const valid = batchVector.response.results
      const malformedResults = kind === 'missing'
        ? valid.slice(0, 1)
        : kind === 'duplicate'
          ? [valid[1]!, valid[1]!]
          : [valid[0]!, { ...valid[1]!, caseId: 'not-requested' }]
      const malformed: ClassifierJudgeBatchResponseInit = {
        schemaVersion: batchVector.response.schemaVersion,
        results: malformedResults,
      }
      const batchAdapter: BatchJudgeAdapter = {
        name: 'batch',
        async judgeBatch() {
          if (kind === 'unavailable') throw new JudgeUnavailableError('batch backend unavailable')
          return malformed
        },
      }
      let fallbackCalls = 0
      const fallback: JudgeAdapter = {
        name: 'fallback',
        async judge(_request: JudgeRequest) {
          fallbackCalls += 1
          return new ClassifierJudgeResponse({ label: 'pass', confidence: 0.95 })
        },
      }

      const results = await new ClassifierJudge([batchAdapter, fallback]).evaluateBatch(
        batchVector.requestCaseIds.map((caseId) => new JudgeRequest(requestFor(caseId))),
        [config(), config()],
      )

      expect(fallbackCalls).toBe(2)
      expect(results.every((result) => result.passed)).toBe(true)
      expect(results.map((result) => result.attempts)).toEqual([2, 2])
      expect(results.every((result) => result.flags.includes('judge_unavailable'))).toBe(true)
    },
  )

  it('collects suite classifier cases before invoking a batch adapter and preserves report order', async () => {
    const registry = new PromptRegistry(registryVector.templates)
    const cases = batchVector.requestCaseIds.map((id) => ({
      id,
      templateId: 'support.reply',
      templateVersion: '2026-07-12',
      variables: { customerName: 'Avery', topic: 'refund status' },
      assertions: [],
      judge: { type: 'classifier' as const, criteria: 'must answer accurately' },
    }))
    let calls = 0
    const adapter: BatchJudgeAdapter = {
      name: 'batch',
      async judgeBatch(requests) {
        calls += 1
        return new ClassifierJudgeBatchResponse({
          schemaVersion: batchVector.response.schemaVersion,
          results: requests.map((request) => new ClassifierJudgeBatchResult({
            caseId: request.caseId,
            response: new ClassifierJudgeResponse({ label: 'pass', confidence: 0.9 }),
          })),
        })
      },
    }

    const suite = new EvalSuite({ id: 'batch-suite', cases })
    const judge = new ClassifierJudge([adapter])
    const report = await suite.run(
      registry,
      (_prompt, testCase) => `answer for ${testCase.id}`,
      { judge },
    )
    const rerun = await suite.run(
      registry,
      (_prompt, testCase) => `answer for ${testCase.id}`,
      { judge },
    )

    expect(calls).toBe(1)
    expect(report.cases.map((testCase) => testCase.id)).toEqual(batchVector.requestCaseIds)
    expect(report.cases.every((testCase) => testCase.passed)).toBe(true)
    expect(rerun.cases.every((testCase) => testCase.passed)).toBe(true)
  })

  it('keeps existing single-request adapters usable for multiple cases', async () => {
    let calls = 0
    const adapter: JudgeAdapter = {
      name: 'single',
      async judge() {
        calls += 1
        return new ClassifierJudgeResponse({ label: 'pass', confidence: 0.9 })
      },
    }
    const results = await new ClassifierJudge([adapter]).evaluateBatch(
      batchVector.requestCaseIds.map((caseId) => new JudgeRequest(requestFor(caseId))),
      [config(), config()],
    )
    expect(calls).toBe(2)
    expect(results.every((result) => result.passed)).toBe(true)
  })

  it('escalates only low-confidence cases to the next batch adapter', async () => {
    const primaryRequests: string[][] = []
    const fallbackRequests: string[][] = []
    const primary: BatchJudgeAdapter = {
      name: 'primary-batch',
      async judgeBatch(requests) {
        primaryRequests.push(requests.map((request) => request.caseId))
        return new ClassifierJudgeBatchResponse({
          schemaVersion: batchVector.response.schemaVersion,
          results: [
            new ClassifierJudgeBatchResult({
              caseId: 'case-a',
              response: new ClassifierJudgeResponse({ label: 'pass', confidence: 0.95 }),
            }),
            new ClassifierJudgeBatchResult({
              caseId: 'case-b',
              response: new ClassifierJudgeResponse({ label: 'pass', confidence: 0.4 }),
            }),
          ],
        })
      },
    }
    const fallback: BatchJudgeAdapter = {
      name: 'fallback-batch',
      async judgeBatch(requests) {
        fallbackRequests.push(requests.map((request) => request.caseId))
        return new ClassifierJudgeBatchResponse({
          schemaVersion: batchVector.response.schemaVersion,
          results: [new ClassifierJudgeBatchResult({
            caseId: 'case-b',
            response: new ClassifierJudgeResponse({ label: 'pass', confidence: 0.92 }),
          })],
        })
      },
    }
    const escalationConfig = new ClassifierJudgeConfig({
      criteria: 'fixture criteria',
      confidenceThreshold: 0.8,
      onLowConfidence: 'escalate',
    })

    const results = await new ClassifierJudge([primary, fallback]).evaluateBatch(
      ['case-a', 'case-b'].map((caseId) => new JudgeRequest(requestFor(caseId))),
      [config(), escalationConfig],
    )

    expect(primaryRequests).toEqual([['case-a', 'case-b']])
    expect(fallbackRequests).toEqual([['case-b']])
    expect(results.map((result) => result.attempts)).toEqual([1, 2])
    expect(results[1]!.escalated).toBe(true)
    expect(results[1]!.action).toBe('escalate')
  })

  it('matches the shared cache-key vector and stores metadata without request text', async () => {
    const input = cacheKeyVector.input
    const readKeys: string[] = []
    const writeKeys: string[] = []
    const values = new Map<string, ClassifierJudgeResult>()
    const cache: ClassifierJudgeCache = {
      get(key) {
        readKeys.push(key)
        return values.get(key)
      },
      set(key, value) {
        writeKeys.push(key)
        values.set(key, value)
      },
      clear() {
        values.clear()
      },
    }
    const adapter: JudgeAdapter = {
      name: input.adapterNames[0]!,
      async judge() {
        return new ClassifierJudgeResponse({ label: 'pass', confidence: 0.95 })
      },
    }
    const request = new JudgeRequest({
      caseId: input.caseId,
      templateId: input.templateId,
      templateVersion: input.templateVersion,
      messages: input.messages,
      criteria: input.criteria,
      response: input.response,
    })
    const judgeConfig = new ClassifierJudgeConfig({
      ...input.policy,
      criteria: input.criteria,
      rubricVersion: input.rubricVersion,
    })

    await new ClassifierJudge([adapter], cache).evaluate(request, judgeConfig)

    expect(readKeys).toEqual([cacheKeyVector.expectedCacheKey])
    expect(writeKeys).toEqual([cacheKeyVector.expectedCacheKey])
    expect(JSON.stringify([...values.values()])).not.toContain(input.response)
    expect(JSON.stringify([...values.values()])).not.toContain(input.criteria)
  })

  it('uses cached batch verdicts, sends only misses, and clears cached results', async () => {
    const calls: string[][] = []
    const adapter: BatchJudgeAdapter = {
      name: 'cache-batch',
      async judgeBatch(requests) {
        calls.push(requests.map((request) => request.caseId))
        return new ClassifierJudgeBatchResponse({
          schemaVersion: batchVector.response.schemaVersion,
          results: requests.map((request) => new ClassifierJudgeBatchResult({
            caseId: request.caseId,
            response: new ClassifierJudgeResponse({ label: 'pass', confidence: 0.95 }),
          })),
        })
      },
    }
    const judge = new ClassifierJudge([adapter], new InMemoryClassifierJudgeCache())
    const requests = ['case-a', 'case-b'].map((caseId) => new JudgeRequest(requestFor(caseId)))
    await judge.evaluateBatch(requests, [config(), config()])
    await judge.evaluateBatch([
      requests[0]!,
      new JudgeRequest({ ...requestFor('case-b'), response: 'changed answer' }),
    ], [config(), config()])

    expect(calls).toEqual([['case-a', 'case-b'], ['case-b']])
    await judge.evaluateBatch(requests, [config(), config()])
    expect(calls).toHaveLength(2)
    judge.clearCache()
    await judge.evaluateBatch(requests, [config(), config()])
    expect(calls).toHaveLength(3)
  })

  it('invalidates results for a new rubric version and does not cache unavailable outcomes', async () => {
    let calls = 0
    const adapter: JudgeAdapter = {
      name: 'single',
      async judge() {
        calls += 1
        return new ClassifierJudgeResponse({ label: 'pass', confidence: 0.95 })
      },
    }
    const judge = new ClassifierJudge([adapter])
    const request = new JudgeRequest(requestFor('case-a'))
    await judge.evaluate(request, new ClassifierJudgeConfig({ criteria: 'fixture criteria', rubricVersion: 'rubric-v1' }))
    await judge.evaluate(request, new ClassifierJudgeConfig({ criteria: 'fixture criteria', rubricVersion: 'rubric-v2' }))
    expect(calls).toBe(2)

    let unavailableCalls = 0
    const unavailable: JudgeAdapter = {
      name: 'unavailable',
      async judge() {
        unavailableCalls += 1
        throw new JudgeUnavailableError('backend unavailable')
      },
    }
    const cache = new InMemoryClassifierJudgeCache()
    const unavailableJudge = new ClassifierJudge([unavailable], cache)
    await unavailableJudge.evaluate(request, config())
    await unavailableJudge.evaluate(request, config())
    expect(unavailableCalls).toBe(2)
    expect(cache.size).toBe(0)
  })
})
