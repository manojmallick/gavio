// Offline example of honoring a provider 429 retry hint.

import { Gateway, RateLimitError } from 'gavio'
import { retryInterceptor } from 'gavio/interceptors/reliability'
import { mockProvider } from 'gavio/providers'

const retryAfterMs = 25
const waits = []
const delegate = mockProvider()
let providerCalls = 0

const adapter = {
  providerName: 'mock',
  async complete(request) {
    providerCalls += 1
    if (providerCalls === 1) {
      throw new RateLimitError('scripted provider 429', {
        statusCode: 429,
        providerRequestId: 'rate-limit-demo',
        retryAfterMs,
      })
    }
    return delegate.complete(request)
  },
  async *stream(request) {
    yield* delegate.stream(request)
  },
  buildStreamResponse(request, content, startedAt) {
    return delegate.buildStreamResponse(request, content, startedAt)
  },
  healthCheck() {
    return delegate.healthCheck()
  },
}

const gateway = new Gateway({ adapter }).use(retryInterceptor({
  maxAttempts: 2,
  jitter: false,
  maxProviderDelayMs: 1000,
  sleep: async (ms) => {
    waits.push(ms)
    await new Promise((resolve) => setTimeout(resolve, ms))
  },
}))

const response = await gateway.complete({
  messages: [{ role: 'user', content: 'Return a short success message.' }],
  model: 'mock',
  provider: 'mock',
})

if (providerCalls !== 2 || waits[0] !== retryAfterMs) {
  throw new Error('provider retry feedback was not honored')
}

console.log(JSON.stringify({
  providerCalls,
  retryAfterMs,
  actualWaitMs: waits[0],
  content: response.content,
}, null, 2))
