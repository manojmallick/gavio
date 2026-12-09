import { describe, expect, it } from 'vitest'

import { auditInterceptor, verifyChain } from '../../src/interceptors/audit/index.js'
import { AuditRecord } from '../../src/interceptors/audit/index.js'
import type { AuditRecord as AuditRecordType } from '../../src/interceptors/audit/index.js'
import {
  ClassifierJudge,
  ClassifierJudgeConfig,
  ClassifierJudgeResponse,
  InMemoryClassifierJudgeCache,
  JudgeRequest,
} from '../../src/prompts/index.js'
import type { JudgeAdapter } from '../../src/prompts/index.js'

function request(): JudgeRequest {
  return new JudgeRequest({
    caseId: 'case-1',
    templateId: 'refund.reply',
    templateVersion: '1.2.0',
    messages: [{ role: 'user', content: 'private prompt text' }],
    criteria: 'private criteria text',
    response: 'private generated answer',
  })
}

function adapter(calls: { value: number }): JudgeAdapter {
  return {
    name: 'fixture-classifier',
    async judge() {
      calls.value += 1
      return new ClassifierJudgeResponse({ label: 'pass', confidence: 0.97 })
    },
  }
}

describe('Classifier judge audit', () => {
  it('writes metadata-only chained records for verdicts, including cache hits', async () => {
    const records: AuditRecordType[] = []
    const audit = auditInterceptor({
      hashChain: true,
      sink: { async write(record) { records.push(record) } },
    })
    const calls = { value: 0 }
    const judge = new ClassifierJudge(
      [adapter(calls)],
      new InMemoryClassifierJudgeCache(),
      audit,
    )
    const config = new ClassifierJudgeConfig({
      criteria: 'private criteria text',
      rubricVersion: '1.2.0',
      rubricId: 'refund-policy',
    })

    await judge.evaluate(request(), config)
    await judge.evaluate(request(), config)

    expect(calls.value).toBe(1)
    expect(records).toHaveLength(2)
    expect(verifyChain(records)).toBe(true)
    expect(records[0]!.classifierJudge).toMatchObject({
      caseId: 'case-1',
      rubricId: 'refund-policy',
      rubricVersion: '1.2.0',
      result: { label: 'pass' },
    })
    const serialized = JSON.stringify(records.map((record) => record.toJSON()))
    expect(serialized).not.toContain('private prompt text')
    expect(serialized).not.toContain('private criteria text')
    expect(serialized).not.toContain('private generated answer')
    expect(records[0]!.promptHash).toMatch(/^[a-f0-9]{64}$/)
    expect(records[0]!.responseHash).toMatch(/^[a-f0-9]{64}$/)

    const verdict = records[0]!.classifierJudge as { result: { label: string } }
    verdict.result.label = 'fail'
    expect(verifyChain(records)).toBe(false)
  })

  it('requires a hash chain and propagates strict sink failures', async () => {
    const unchained = auditInterceptor({ sink: { async write() {} } })
    const judge = new ClassifierJudge([adapter({ value: 0 })], undefined, unchained)
    await expect(judge.evaluate(request(), new ClassifierJudgeConfig({ criteria: 'criteria' })))
      .rejects.toThrow('hashChain: true')

    const failing = auditInterceptor({
      hashChain: true,
      sink: { async write() { throw new Error('audit storage unavailable') } },
    })
    const failingJudge = new ClassifierJudge([adapter({ value: 0 })], undefined, failing)
    await expect(failingJudge.evaluate(request(), new ClassifierJudgeConfig({ criteria: 'criteria' })))
      .rejects.toThrow('audit storage unavailable')
  })

  it('keeps the pre-F-EVAL-13 hash when classifier metadata is absent', () => {
    const record = new AuditRecord({
      traceId: 'legacy',
      provider: 'test',
      model: 'fixture',
      timestampUtc: '2026-01-01T00:00:00+00:00',
    })

    expect(record.toJSON()).not.toHaveProperty('classifierJudge')
    expect(record.contentHash()).toBe('66f6d20242604c9ee5f9ddafff52c12c2e95c15bb43ec0b44d44ccdc52df6f08')
  })
})
