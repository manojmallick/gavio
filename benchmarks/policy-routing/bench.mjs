import os from 'node:os'
import { performance } from 'node:perf_hooks'
import { GavioRequest, GavioResponse, InterceptorContext, RateLimitError, TokenUsage } from 'gavio'
import { policyRouter } from 'gavio/interceptors/reliability'

class FixtureAdapter {
  providerName = 'mock'
  endpointRegions = [{ id: 'eu-west-fixture', jurisdiction: 'eu' }]
  calls = 0

  constructor(fails = false) { this.fails = fails }

  async complete(request) {
    this.calls += 1
    if (this.fails) throw new RateLimitError('scripted 429', { statusCode: 429 })
    return new GavioResponse({
      traceId: request.traceId,
      content: 'ok',
      model: request.model,
      provider: this.providerName,
      usage: new TokenUsage(1, 1),
    })
  }

  async healthCheck() { return true }
}

function buildRouter(primaryFails, maxOperations) {
  const primary = new FixtureAdapter(primaryFails)
  const backup = new FixtureAdapter()
  const expensive = new FixtureAdapter()
  const router = policyRouter({
    candidates: [
      { routeId: 'backup', adapter: backup, model: 'fixture-backup', capabilities: ['chat'], weight: 1, priority: 1, estimatedCostUsd: 0.015 },
      { routeId: 'primary', adapter: primary, model: 'fixture-primary', capabilities: ['chat'], weight: 3, priority: 5, estimatedCostUsd: 0.010 },
      { routeId: 'expensive', adapter: expensive, model: 'fixture-expensive', capabilities: ['chat'], weight: 100, priority: 10, estimatedCostUsd: 0.090 },
    ],
    requiredCapabilities: ['chat'],
    maxEstimatedCostUsd: 0.020,
    seed: 'example-v4.1',
    maxAttemptsPerRoute: 1,
    circuitFailureThreshold: maxOperations + 1,
  })
  return { router, primary, backup }
}

function percentile(samples, fraction) {
  return samples[Math.min(samples.length - 1, Math.floor((samples.length - 1) * fraction))]
}

async function measure(primaryFails, iterations, warmup) {
  const { router, primary, backup } = buildRouter(primaryFails, iterations + warmup)
  const request = new GavioRequest({
    messages: [{ role: 'user', content: 'fixture' }],
    provider: 'mock',
    model: 'fixture-primary',
    traceId: 'policy-routing-benchmark',
    residency: 'eu',
    metadata: { routingKey: 'route-demo' },
  })
  async function once() {
    const ctx = InterceptorContext.fromRequest(request)
    const response = await router.around(request, ctx, async (req) => {
      const adapter = ctx.state['gavio:active-provider-adapter']
      return adapter.complete(req)
    })
    return { ctx, response }
  }
  for (let i = 0; i < warmup; i++) await once()
  const samples = []
  let lastCtx
  const allStarted = performance.now()
  for (let i = 0; i < iterations; i++) {
    const started = performance.now()
    ;({ ctx: lastCtx } = await once())
    samples.push((performance.now() - started) * 1000)
  }
  samples.sort((left, right) => left - right)
  const totalSeconds = (performance.now() - allStarted) / 1000
  const decision = lastCtx.state['gavio:routing-decision']
  return {
    case: primaryFails ? 'rate-limit-fallback' : 'weighted-primary-success',
    iterations,
    p50Us: Number(percentile(samples, 0.50).toFixed(3)),
    p95Us: Number(percentile(samples, 0.95).toFixed(3)),
    meanUs: Number((samples.reduce((sum, value) => sum + value, 0) / samples.length).toFixed(3)),
    requestsPerSecond: Number((iterations / totalSeconds).toFixed(2)),
    selectedRoute: decision.selectedRoute,
    attemptsPerRequest: decision.attempts.length,
    retryCountPerRequest: lastCtx.retryCount,
    excludedRoutes: decision.excludedRoutes,
    adapterCalls: { primary: primary.calls, backup: backup.calls },
  }
}

const iterations = Math.max(100, Number.parseInt(process.env.POLICY_ROUTING_ITERATIONS ?? '5000', 10))
const warmup = 500
const results = [await measure(false, iterations, warmup), await measure(true, iterations, warmup)]
console.log(JSON.stringify({
  benchmark: 'gavio-policy-routing-local-v1',
  sdk: 'javascript',
  node: process.version,
  platform: `${os.platform()} ${os.arch()}`,
  warmup,
  seed: 'example-v4.1',
  requestKey: 'route-demo',
  results,
}, null, 2))
