import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { buildTaskRecords } from '../../src/inspector/analytics.js'
import type { SummaryLike, TaskRecord } from '../../src/inspector/analytics.js'

interface TaskRecordCase {
  id: string
  summaries: SummaryLike[]
  expected: TaskRecord
}

const cases = (JSON.parse(readFileSync(
  new URL('../../../../test-vectors/task-record/task-record.json', import.meta.url),
  'utf-8',
)) as { cases: TaskRecordCase[] }).cases

describe('shared task-record vectors', () => {
  for (const testCase of cases) {
    it(testCase.id, () => {
      expect(buildTaskRecords(testCase.summaries)).toEqual([testCase.expected])
    })
  }

  it('does not copy prompt, response, or tool arguments into records', () => {
    const records = buildTaskRecords([{
      traceId: 'trace-privacy',
      status: 'ok',
      prompt: 'sensitive prompt',
      content: 'sensitive response',
      toolCalls: [{ name: 'lookup', arguments: { secret: 'sensitive-value' } }],
    } as SummaryLike])
    const encoded = JSON.stringify(records)
    expect(encoded).not.toContain('sensitive')
    expect(encoded).not.toContain('arguments')
  })
})
