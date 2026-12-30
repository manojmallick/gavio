// Offline F-REL-10 example with a scripted provider stream.

import { Gateway } from 'gavio'
import { piiStreamJudge } from 'gavio/interceptors/pii'
import { mockProvider } from 'gavio/providers'

const chunks = [
  'Safe text before any sensitive data. This sentence is intentionally longer than the 64-character lookbehind buffer so the example can emit safe text before the breach. ',
  'The account is GB82 WEST 1234 5698',
  ' 7654 32 and this chunk must never be consumed.',
  'A provider tail after the breach must never arrive.',
]
const adapter = {
  providerName: 'mock',
  consumedChunks: 0,
  async complete(request) {
    return delegate.complete(request)
  },
  async *stream() {
    for (const chunk of chunks) {
      this.consumedChunks++
      yield chunk
    }
  },
  buildStreamResponse(request, content, startedAt) {
    return delegate.buildStreamResponse(request, content, startedAt)
  },
  healthCheck() {
    return delegate.healthCheck()
  },
}
const delegate = mockProvider()
const gateway = new Gateway({ adapter }).use(piiStreamJudge())
let safePrefix = ''
let blocked = false
let errorMessage = null

try {
  for await (const chunk of gateway.stream({
    messages: [{ role: 'user', content: 'Check the generated account details.' }],
  })) {
    safePrefix += chunk
  }
} catch (error) {
  blocked = error?.name === 'PiiBlockedError'
  errorMessage = error?.message ?? String(error)
}

console.log(JSON.stringify({
  blocked,
  safePrefix,
  safePrefixContainsIban: safePrefix.includes('GB82'),
  providerChunksConsumed: adapter.consumedChunks,
  providerChunksAvailable: chunks.length,
  errorMessage,
}, null, 2))
