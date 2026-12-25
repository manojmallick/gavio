// Offline loop-progress demonstration with caller-declared synthetic signals.

import assert from 'node:assert/strict'
import { Gateway, LoopGuardError, ToolCall } from 'gavio'
import { LoopGuardStore, loopGuard } from 'gavio/interceptors/reliability'
import { mockProvider } from 'gavio/testing'

const messages = [{ role: 'user', content: 'check the synthetic job status' }]
const pollingCall = new ToolCall({ id: 'poll-1', name: 'check_status', arguments: { job: 'synthetic-job' } })
const base = mockProvider({ response: 'status checked' })
let dispatches = 0
const provider = {
  providerName: 'mock',
  async complete(request) {
    dispatches += 1
    const response = await base.complete(request)
    response.toolCalls = [pollingCall]
    return response
  },
  async healthCheck() {
    return true
  },
}
const store = new LoopGuardStore()
const gateway = new Gateway({ model: 'mock' }).withAdapter(provider).use(
  loopGuard({
    policy: { id: 'loop-progress-demo', maxSteps: 12, maxRepeatedToolCalls: 3 },
    store,
  }),
)

for (let counter = 0; counter < 5; counter += 1) {
  await gateway.complete({
    messages,
    metadata: {
      runId: 'progress-demo',
      loopGuardProgressCounter: counter,
      loopGuardPriorAttemptRef: `progress-attempt-${counter - 1}`,
    },
  })
}
console.log(`Progressing repeated polls admitted: 5 of 5, dispatches ${dispatches}`)

for (let attempt = 0; attempt < 3; attempt += 1) {
  await gateway.complete({
    messages,
    metadata: {
      runId: 'stalled-demo',
      loopGuardProgressCounter: 0,
      loopGuardPriorAttemptRef: `stalled-attempt-${attempt - 1}`,
    },
  })
}
try {
  await gateway.complete({
    messages,
    metadata: {
      runId: 'stalled-demo',
      loopGuardProgressCounter: 0,
      loopGuardPriorAttemptRef: 'stalled-attempt-2',
    },
  })
  throw new Error('the stalled repeated action was not stopped')
} catch (error) {
  if (!(error instanceof LoopGuardError)) throw error
  console.log(
    `Stalled repeat blocked before attempt 4: blocked=${error.decision.blocked}, ` +
      `reason=${error.decision.reason}, prior=${error.decision.priorAttemptRef}`,
  )
  assert.equal(error.decision.breached, 'repeated_tool_call')
}

await gateway.complete({
  messages,
  metadata: {
    runId: 'stalled-demo',
    loopGuardProgressCounter: 1,
    loopGuardPriorAttemptRef: 'stalled-attempt-3-after-state-change',
  },
})
console.log(`Recovery after a declared state change admitted, dispatches ${dispatches}`)
console.log('The progress counter is caller-declared and is not independently verified')
assert.equal(dispatches, 9)
