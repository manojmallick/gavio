import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { Gateway } from '../../src/gateway.js'
import { AuditInterceptor } from '../../src/interceptors/audit/interceptor.js'
import type { AuditRecord } from '../../src/interceptors/audit/record.js'
import type { AuditSink } from '../../src/interceptors/audit/sink.js'
import { fallbackChain } from '../../src/interceptors/reliability/fallback.js'
import { ProviderError, ResidencyPolicyBlockedError } from '../../src/errors.js'
import type { ProviderAdapter } from '../../src/providers/base.js'
import { evaluateResidency } from '../../src/residency.js'
import type { EndpointRegion } from '../../src/residency.js'
import { GavioResponse } from '../../src/response.js'

interface ResidencyVector {
  id: string
  requestedResidency: 'eu' | string[] | null
  endpointRegions: EndpointRegion[]
  allowed: boolean | null
}

function vectors(): ResidencyVector[] {
  return JSON.parse(
    readFileSync(new URL('../../../../test-vectors/residency/residency.json', import.meta.url), 'utf8'),
  ).cases as ResidencyVector[]
}

class MemorySink implements AuditSink {
  records: AuditRecord[] = []
  async write(record: AuditRecord): Promise<void> {
    this.records.push(record)
  }
}

function countingAdapter(options: {
  regions?: EndpointRegion[]
  failure?: Error
  response?: string
} = {}): ProviderAdapter & { calls: number } {
  return {
    providerName: 'mock',
    endpointRegions: options.regions ?? [],
    calls: 0,
    async complete(request) {
      this.calls += 1
      if (options.failure) throw options.failure
      return new GavioResponse({
        traceId: request.traceId,
        content: options.response ?? 'ok',
        model: request.model,
        provider: 'mock',
      })
    },
    async healthCheck() {
      return true
    },
  }
}

describe('shared test-vectors — residency/residency.json', () => {
  for (const vector of vectors()) {
    it(vector.id, () => {
      const decision = evaluateResidency(vector.requestedResidency, vector.endpointRegions)
      expect(decision?.allowed ?? null).toBe(vector.allowed)
    })
  }
})

describe('F-RES-01 gateway enforcement', () => {
  it('blocks unknown regions before calling the adapter and records metadata only', async () => {
    const adapter = countingAdapter()
    const sink = new MemorySink()
    const gateway = new Gateway({ adapter }).use(new AuditInterceptor({ sink }))

    await expect(
      gateway.complete({ messages: [{ role: 'user', content: 'private prompt' }], residency: 'eu' }),
    ).rejects.toBeInstanceOf(ResidencyPolicyBlockedError)

    expect(adapter.calls).toBe(0)
    expect(sink.records[0]?.status).toBe('blocked')
    expect(sink.records[0]?.dataResidency[0]?.['outcome']).toBe('deny')
    expect(sink.records[0]?.toCanonicalJson()).not.toContain('private prompt')
  })

  it('records would_block in dry-run and never sends the request', async () => {
    const adapter = countingAdapter()
    const sink = new MemorySink()
    const gateway = new Gateway({ adapter, dryRun: true }).use(new AuditInterceptor({ sink }))

    await expect(
      gateway.complete({ messages: [{ role: 'user', content: 'private prompt' }], residency: 'eu' }),
    ).rejects.toBeInstanceOf(ResidencyPolicyBlockedError)

    expect(adapter.calls).toBe(0)
    expect(sink.records[0]?.dataResidency[0]?.['outcome']).toBe('would_block')
  })

  it('skips nonmatching fallback regions and uses a matching fallback', async () => {
    const eu = { id: 'eu-west-1', jurisdiction: 'eu' }
    const us = { id: 'us-east-1', jurisdiction: 'us' }
    const primary = countingAdapter({ regions: [eu], failure: new ProviderError('primary down') })
    const denied = countingAdapter({ regions: [us], response: 'must not be used' })
    const allowed = countingAdapter({ regions: [eu], response: 'eu fallback' })
    const gateway = new Gateway({ adapter: primary }).use(fallbackChain({ fallbacks: [denied, allowed] }))

    const response = await gateway.complete({ messages: [{ role: 'user', content: 'hi' }], residency: 'eu' })

    expect(response.content).toBe('eu fallback')
    expect(primary.calls).toBe(1)
    expect(denied.calls).toBe(0)
    expect(allowed.calls).toBe(1)
  })

  it('blocks when every fallback region mismatches', async () => {
    const primary = countingAdapter({
      regions: [{ id: 'eu-west-1', jurisdiction: 'eu' }],
      failure: new ProviderError('primary down'),
    })
    const fallback = countingAdapter({ regions: [{ id: 'us-east-1', jurisdiction: 'us' }] })
    const gateway = new Gateway({ adapter: primary }).use(fallbackChain({ fallbacks: [fallback] }))

    await expect(
      gateway.complete({ messages: [{ role: 'user', content: 'hi' }], residency: 'eu' }),
    ).rejects.toBeInstanceOf(ResidencyPolicyBlockedError)

    expect(fallback.calls).toBe(0)
  })
})
