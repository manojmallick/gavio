import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { ProviderError, RateLimitError, ServerError, TimeoutError } from '../../src/errors.js'
import { InterceptorContext } from '../../src/context.js'
import { Gateway } from '../../src/gateway.js'
import {
  ACTIVE_ADAPTER_KEY,
  policyRouter,
  weightedRouteIndex,
} from '../../src/interceptors/reliability/router.js'
import type { ProviderAdapter } from '../../src/providers/base.js'
import { GavioRequest } from '../../src/request.js'
import { GavioResponse } from '../../src/response.js'
import { TokenUsage } from '../../src/types.js'

const vectors = JSON.parse(readFileSync(new URL('../../../../test-vectors/routing/v4.1-policy-routing.json', import.meta.url), 'utf8')) as {
  cases: Array<{
    seed: string
    requestKey: string
    routes: Array<{ routeId: string; weight: number }>
    expectedHash: string
    expectedBucket: number
    expectedRoute: string
  }>
}
const routeIdEncoder = new TextEncoder()

function compareRouteIds(left: string, right: string): number {
  const leftBytes = routeIdEncoder.encode(left)
  const rightBytes = routeIdEncoder.encode(right)
  const sharedLength = Math.min(leftBytes.length, rightBytes.length)
  for (let index = 0; index < sharedLength; index++) {
    if (leftBytes[index] !== rightBytes[index]) return leftBytes[index]! - rightBytes[index]!
  }
  return leftBytes.length - rightBytes.length
}

class RouteAdapter implements ProviderAdapter {
  readonly providerName = 'mock'
  readonly endpointRegions: readonly { id: string; jurisdiction: string }[]
  readonly calls: string[] = []
  failure: Error | undefined

  constructor(regions: Array<{ id: string; jurisdiction: string }> = [], failure?: Error) {
    this.endpointRegions = regions
    this.failure = failure
  }

  async complete(request: GavioRequest): Promise<GavioResponse> {
    this.calls.push(request.model)
    if (this.failure !== undefined) throw this.failure
    return new GavioResponse({
      traceId: request.traceId,
      content: `mock:${request.model}`,
      model: request.model,
      provider: this.providerName,
      usage: new TokenUsage(1, 1),
    })
  }

  async healthCheck(): Promise<boolean> { return true }
}

function request(traceId: string, extra: Partial<ConstructorParameters<typeof GavioRequest>[0]> = {}): GavioRequest {
  return new GavioRequest({
    messages: [{ role: 'user', content: 'hello' }],
    model: 'initial',
    provider: 'mock',
    traceId,
    ...extra,
  })
}

async function runRouter(
  router: ReturnType<typeof policyRouter>,
  req: GavioRequest,
): Promise<{ response: GavioResponse; ctx: InterceptorContext }> {
  const ctx = InterceptorContext.fromRequest(req)
  const response = await router.around(req, ctx, async (rerouted) => {
    const adapter = ctx.state[ACTIVE_ADAPTER_KEY] as ProviderAdapter
    return adapter.complete(rerouted)
  })
  return { response, ctx }
}

describe('policyRouter', () => {
  it('matches shared FNV-1a weighted-selection vectors', () => {
    for (const vector of vectors.cases) {
      const selected = weightedRouteIndex(vector.seed, vector.requestKey, vector.routes)
      const sorted = [...vector.routes].sort((a, b) => compareRouteIds(a.routeId, b.routeId))
      expect(selected.hash.toString(16).padStart(8, '0')).toBe(vector.expectedHash)
      expect(selected.bucket).toBe(vector.expectedBucket)
      expect(sorted[selected.index]?.routeId).toBe(vector.expectedRoute)
    }
  })

  it('uses the selected adapter through Gateway executor with provider trace details', async () => {
    const first = new RouteAdapter()
    const second = new RouteAdapter()
    const router = policyRouter({
      candidates: [
        { routeId: 'first', adapter: first, model: 'one' },
        { routeId: 'second', adapter: second, model: 'two' },
      ],
    })
    const gateway = new Gateway({
      adapter: first,
      inspect: { enabled: true, mode: 'metadata', startServer: false },
    }).use(router)
    const events: Array<{ type: string; data: Record<string, unknown> }> = []
    gateway.inspector?.bus.subscribe((event) => events.push(event))
    const response = await gateway.complete({ messages: [{ role: 'user', content: 'hello' }] })
    expect([first.calls.length, second.calls.length].reduce((a, b) => a + b, 0)).toBe(1)
    expect(response.content).toMatch(/^mock:(one|two)$/)
    const start = events.find((event) => event.type === 'provider.call.start')
    expect(start?.data['routing']).toMatchObject({ selectionReason: 'weighted_hash_bucket' })
  })

  it('filters candidates by tools, residency, and caller-supplied estimated cost', async () => {
    const eu = new RouteAdapter([{ id: 'eu-west', jurisdiction: 'eu' }])
    const us = new RouteAdapter([{ id: 'us-east', jurisdiction: 'us' }])
    const router = policyRouter({
      candidates: [
        { routeId: 'eu-tools', adapter: eu, model: 'eu-model', capabilities: ['tools'], estimatedCostUsd: 0.01 },
        { routeId: 'us-tools', adapter: us, model: 'us-model', capabilities: ['tools'], weight: 100, estimatedCostUsd: 0.02 },
        { routeId: 'no-tools', adapter: new RouteAdapter(), model: 'cheap', estimatedCostUsd: 0.001 },
      ],
      maxEstimatedCostUsd: 0.015,
    })
    const req = request('trace-eligible', {
      residency: 'eu',
      tools: [{ name: 'lookup' }],
    })
    const { response, ctx } = await runRouter(router, req)
    expect(response.content).toBe('mock:eu-model')
    expect(eu.calls).toEqual(['eu-model'])
    expect(us.calls).toEqual([])
    expect(ctx.state['gavio:routing-decision']).toMatchObject({
      excludedRoutes: [
        { routeId: 'us-tools', reason: 'residency' },
        { routeId: 'no-tools', reason: 'missing_capability:tools' },
      ],
    })
  })

  it('retries transient errors a bounded number of times, then tries fallback', async () => {
    const primary = new RouteAdapter([], new RateLimitError('limited', { statusCode: 429 }))
    const fallback = new RouteAdapter()
    const router = policyRouter({
      candidates: [
        { routeId: 'a-primary', adapter: primary, model: 'p', priority: 5 },
        { routeId: 'z-fallback', adapter: fallback, model: 'f', priority: 1 },
      ],
      seed: 'retry-test',
      maxAttemptsPerRoute: 2,
    })
    const { response, ctx } = await runRouter(router, request('trace-retry'))
    expect(response.content).toBe('mock:f')
    expect(primary.calls).toEqual(['p', 'p'])
    expect(fallback.calls).toEqual(['f'])
    expect(ctx.retryCount).toBe(2)
    expect((ctx.state['gavio:routing-decision'] as { attempts: unknown[] }).attempts).toHaveLength(3)
  })

  it('falls back after timeout and server failures', async () => {
    for (const failure of [new TimeoutError('timed out'), new ServerError('server error', { statusCode: 503 })]) {
      const primary = new RouteAdapter([], failure)
      const fallback = new RouteAdapter()
      const router = policyRouter({
        candidates: [
          { routeId: 'a-primary', adapter: primary, model: 'p' },
          { routeId: 'z-fallback', adapter: fallback, model: 'f' },
        ],
        seed: 'retry-test',
      })
      const { response, ctx } = await runRouter(router, request('trace-retry'))
      expect(response.content).toBe('mock:f')
      expect(ctx.retryCount).toBe(1)
      expect(ctx.retryCauses[0]?.retrying).toBe(true)
    }
  })

  it('does not retry or fall back on authentication failures', async () => {
    const primary = new RouteAdapter([], new ProviderError('unauthorized', { statusCode: 401 }))
    const fallback = new RouteAdapter()
    const router = policyRouter({
      candidates: [
        { routeId: 'a-primary', adapter: primary, model: 'p' },
        { routeId: 'z-fallback', adapter: fallback, model: 'f' },
      ],
      seed: 'auth-test',
    })
    await expect(runRouter(router, request('trace-auth'))).rejects.toThrow('unauthorized')
    expect(primary.calls).toEqual(['p'])
    expect(fallback.calls).toEqual([])
  })

  it('opens a per-route circuit and excludes it from later decisions', async () => {
    const primary = new RouteAdapter([], new RateLimitError('limited', { statusCode: 429 }))
    const fallback = new RouteAdapter()
    const router = policyRouter({
      candidates: [
        { routeId: 'a-primary', adapter: primary, model: 'p' },
        { routeId: 'z-fallback', adapter: fallback, model: 'f' },
      ],
      seed: 'retry-test',
      circuitFailureThreshold: 1,
    })
    await runRouter(router, request('trace-retry'))
    const { ctx } = await runRouter(router, request('trace-retry'))
    expect(primary.calls).toEqual(['p'])
    expect(fallback.calls).toEqual(['f', 'f'])
    expect(ctx.state['gavio:routing-decision']).toMatchObject({
      excludedRoutes: [{ routeId: 'a-primary', reason: 'circuit_open' }],
    })
  })
})
