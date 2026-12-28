import { Gateway, GavioResponse, RateLimitError, TokenUsage } from 'gavio'
import { policyRouter } from 'gavio/interceptors/reliability'

class FixtureAdapter {
  providerName = 'openai'
  endpointRegions = [{ id: 'eu-west-fixture', jurisdiction: 'eu' }]
  calls = 0

  constructor({ fails = false } = {}) {
    this.fails = fails
  }

  async complete(request) {
    this.calls += 1
    if (this.fails) throw new RateLimitError('scripted 429 response', { statusCode: 429 })
    return new GavioResponse({
      traceId: request.traceId,
      content: 'The backup route completed the scripted request.',
      model: request.model,
      provider: this.providerName,
      modelVersion: request.model,
      usage: new TokenUsage(21, 9),
      latencyMs: 1,
      metadata: { usageBasis: 'provider-reported' },
    })
  }

  async healthCheck() { return true }
}

const primary = new FixtureAdapter({ fails: true })
const backup = new FixtureAdapter()
const expensive = new FixtureAdapter()
const router = policyRouter({
  candidates: [
    { routeId: 'backup', adapter: backup, model: 'fixture-backup', capabilities: ['chat'], weight: 1, priority: 1, estimatedCostUsd: 0.015 },
    { routeId: 'primary', adapter: primary, model: 'fixture-primary', capabilities: ['chat'], weight: 3, priority: 5, estimatedCostUsd: 0.01 },
    { routeId: 'expensive', adapter: expensive, model: 'fixture-expensive', capabilities: ['chat'], weight: 100, estimatedCostUsd: 0.09 },
  ],
  requiredCapabilities: ['chat'],
  maxEstimatedCostUsd: 0.02,
  seed: 'example-v4.1',
  maxAttemptsPerRoute: 1,
})
const gateway = new Gateway({
  adapter: primary,
  model: 'fixture-primary',
  inspect: { enabled: true, mode: 'metadata', startServer: false },
}).use(router)
const events = []
gateway.inspector?.bus.subscribe((event) => events.push(event))
const response = await gateway.complete({
  messages: [{ role: 'user', content: 'Route this scripted request.' }],
  residency: 'eu',
  metadata: { routingKey: 'route-demo' },
})
const traceEnd = events.find((event) => event.type === 'trace.end')
console.log(JSON.stringify({
  provider: response.provider,
  model: response.model,
  content: response.content,
  retryCount: traceEnd?.data.retryCount,
  routing: traceEnd?.data.routing,
  providerAttempts: events
    .filter((event) => event.type === 'provider.call.start')
    .map((event) => event.data.routing),
}, null, 2))
