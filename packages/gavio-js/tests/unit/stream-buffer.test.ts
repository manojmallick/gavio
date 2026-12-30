import { describe, it, expect } from 'vitest'
import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { Gateway } from '../../src/gateway.js'
import { StreamBuffer } from '../../src/interceptors/reliability/index.js'
import { piiStreamJudge } from '../../src/interceptors/pii/index.js'
import { PiiBlockedError } from '../../src/errors.js'
import {
  auditInterceptor,
  type AuditSink,
  type AuditRecord,
} from '../../src/interceptors/audit/index.js'
import type { ExecutorPolicy, Interceptor, StreamingInterceptor } from '../../src/interceptors/base.js'
import { InMemoryStrictBudgetStore, StrictBudgetPolicy } from '../../src/interceptors/governance/strict-budget.js'
import { InterceptorContext } from '../../src/context.js'
import { GavioResponse } from '../../src/response.js'
import { BaseProviderAdapter } from '../../src/providers/base.js'
import type { GavioRequest } from '../../src/request.js'

class Collector implements AuditSink {
  records: AuditRecord[] = []
  async write(record: AuditRecord): Promise<void> {
    this.records.push(record)
  }
}

/** A post-interceptor that rewrites the response content. */
const shout: Interceptor = {
  name: 'shout',
  async after(response: GavioResponse, _ctx: InterceptorContext): Promise<GavioResponse> {
    response.content = response.content.toUpperCase()
    return response
  },
}

const collect = async (gen: AsyncGenerator<string>): Promise<string> => {
  let out = ''
  for await (const chunk of gen) out += chunk
  return out
}

interface StreamJudgeVector {
  chunks: string[]
  expectedSafePrefix: string
  consumedChunks: number
}

const streamVector = JSON.parse(
  readFileSync(new URL('../../../../test-vectors/stream-judge/iban-hard-stop.json', import.meta.url), 'utf8'),
) as StreamJudgeVector

class ScriptedAdapter extends BaseProviderAdapter {
  consumedChunks = 0

  constructor(private readonly chunks: string[]) {
    super()
  }

  get providerName(): string {
    return 'mock'
  }

  async complete(_request: GavioRequest): Promise<GavioResponse> {
    throw new Error('complete is not used by this test')
  }

  async *stream(_request: GavioRequest): AsyncIterable<string> {
    for (const chunk of this.chunks) {
      this.consumedChunks++
      yield chunk
    }
  }

  async healthCheck(): Promise<boolean> {
    return true
  }
}

describe('streaming reliability / StreamBuffer (F-REL-06)', () => {
  it('StreamBuffer accumulates chunks', () => {
    const buf = new StreamBuffer()
    expect(buf.text()).toBe('')
    expect(buf.length).toBe(0)
    buf.append('ab')
    buf.append('cd')
    expect(buf.text()).toBe('abcd')
    expect(buf.length).toBe(4)
  })

  it('emits the buffered content', async () => {
    const gw = new Gateway({ devMode: true })
    const full = await collect(gw.stream({ messages: [{ role: 'user', content: 'hi there' }] }))
    expect(full.trim()).toBe('[mock reply] hi there')
  })

  it('skips streaming interceptors marked unsafe for dry-run', async () => {
    let calls = 0
    const unsafe: StreamingInterceptor = {
      name: 'unsafe-stream-hook',
      dryRunSafe: false,
      onStreamChunk(text) {
        calls++
        return { text }
      },
    }
    const gw = new Gateway({ adapter: new ScriptedAdapter(['safe text']), dryRun: true }).use(unsafe)
    expect(await collect(gw.stream({ messages: [{ role: 'user', content: 'check' }] }))).toBe('safe text')
    expect(calls).toBe(0)
  })

  it('reserves and settles a stream while excluding unrelated executor policies', async () => {
    const store = new InMemoryStrictBudgetStore()
    let unrelatedPolicyCalls = 0
    const unrelatedPolicy: ExecutorPolicy = {
      name: 'stream-retry-policy',
      isExecutorPolicy: true,
      async around(request, _ctx, callNext) {
        unrelatedPolicyCalls++
        return callNext(request)
      },
    }
    const strict = new StrictBudgetPolicy({
      policyId: 'stream-test',
      resolveAdmission: () => ({
        limits: [{ scope: 'stream-tenant', capUsd: '1.00' }],
        requestUpperBoundUsd: '0.30',
      }),
      resolveActualUsd: () => '0.20',
      store,
    })
    const gw = new Gateway({ devMode: true }).use(unrelatedPolicy).use(strict)
    const full = await collect(gw.stream({ messages: [{ role: 'user', content: 'stream once' }] }))
    expect(full).toContain('stream once')
    expect(unrelatedPolicyCalls).toBe(0)
    expect(store.totals('stream-tenant')).toEqual({
      settledUsd: '0.200000000000',
      reservedUsd: '0.000000000000',
    })
  })

  it('runs post-interceptors on the full buffered response', async () => {
    const sink = new Collector()
    const gw = new Gateway({ devMode: true }).use(auditInterceptor({ sink }))
    const full = await collect(gw.stream({ messages: [{ role: 'user', content: 'hello world' }] }))

    expect(sink.records).toHaveLength(1)
    const expected = createHash('sha256').update(full, 'utf-8').digest('hex')
    expect(sink.records[0]!.responseHash).toBe(expected)
    expect(sink.records[0]!.interceptorsFired).toContain('audit')
  })

  it('a post-interceptor rewrite is visible to the caller', async () => {
    const gw = new Gateway({ devMode: true }).use(shout)
    const full = await collect(gw.stream({ messages: [{ role: 'user', content: 'quiet' }] }))
    expect(full).toBe(full.toUpperCase())
    expect(full).toContain('[MOCK REPLY] QUIET')
  })

  it('stops a provider stream on an IBAN split across chunks and emits only the safe prefix', async () => {
    const adapter = new ScriptedAdapter(streamVector.chunks)
    const gw = new Gateway({
      adapter,
      inspect: { enabled: true, startServer: false },
    }).use(piiStreamJudge())
    const output: string[] = []
    let caught: unknown

    try {
      for await (const chunk of gw.stream({ messages: [{ role: 'user', content: 'check output' }] })) {
        output.push(chunk)
      }
    } catch (error) {
      caught = error
    }

    expect(output.join('')).toBe(streamVector.expectedSafePrefix)
    expect(output.join('')).not.toContain('GB82')
    expect(adapter.consumedChunks).toBe(streamVector.consumedChunks)
    expect(caught).toBeInstanceOf(PiiBlockedError)
    expect((caught as PiiBlockedError).entityTypes).toContain('IBAN')
    const summary = gw.inspector?.buffer.list().at(-1)
    expect(summary?.status).toBe('blocked')
    const trace = summary === undefined ? undefined : gw.inspector?.buffer.get(summary.traceId)
    const judgeEvent = trace?.events.find(
      (event) => event.type === 'interceptor.after.end' && event.data['name'] === 'pii_stream_judge',
    )
    expect(judgeEvent?.data['decision']).toMatchObject({
      pii_stream_judge: { stream: { action: 'block', entityTypes: ['IBAN'] } },
    })
  })

  it('rechecks final post-interceptor output before any text is emitted', async () => {
    const adapter = new ScriptedAdapter(['safe provider output'])
    const injectIban: Interceptor = {
      name: 'inject-iban',
      after(response) {
        return response.copyWithContent(`${response.content} GB82 WEST 1234 5698 7654 32`)
      },
    }
    const gw = new Gateway({ adapter }).use(piiStreamJudge()).use(injectIban)
    const output: string[] = []
    let caught: unknown

    try {
      for await (const chunk of gw.stream({ messages: [{ role: 'user', content: 'check output' }] })) {
        output.push(chunk)
      }
    } catch (error) {
      caught = error
    }

    expect(output).toEqual([])
    expect(caught).toBeInstanceOf(PiiBlockedError)
  })
})


describe('PiiStreamJudge dry-run and Inspector metadata', () => {
  it('records a split match once and attaches its decision during the final hook', async () => {
    const judge = piiStreamJudge()
    const ctx = new InterceptorContext({ traceId: 'stream-dry-run', dryRun: true })
    ctx.state['gavio:streaming'] = true
    const state: Record<string, unknown> = {}
    const raw = 'Account GB82 WEST 1234 5698 7654 32. '
    let output = ''
    const chunks = ['Account GB82 WEST 1234 ', '5698 7654 32. ', 'More safe text.']
    let rawText = ''
    for (let chunkIndex = 0; chunkIndex < chunks.length; chunkIndex++) {
      const chunk = chunks[chunkIndex]!
      rawText += chunk
      const decision = await judge.onStreamChunk(
        chunk,
        { rawText, outputText: output, chunkIndex, state, final: false },
        ctx,
      )
      output += decision.text
    }
    const final = await judge.onStreamChunk(
      '',
      { rawText, outputText: output, chunkIndex: chunks.length, state, final: true },
      ctx,
    )
    output += final.text
    expect(output).toContain('GB82 WEST 1234 5698 7654 32')
    expect(ctx.piiEntityCounts['IBAN']).toBe(1)
    expect(ctx.drainInspectEntries()).toBeUndefined()
    await judge.after?.(
      new GavioResponse({ traceId: 'stream-dry-run', content: raw, model: 'mock', provider: 'mock' }),
      ctx,
    )
    expect(ctx.piiEntityCounts['IBAN']).toBe(1)
    expect(ctx.drainInspectEntries()).toMatchObject({
      pii_stream_judge: { stream: { action: 'would_block', entityTypes: ['IBAN'] } },
    })
  })
})
