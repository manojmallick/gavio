// Offline exact-pricing and task-reconciliation walkthrough.

import { readFile } from 'node:fs/promises'
import { PricingProvider } from 'gavio'
import { buildCostReconciliationReport } from 'gavio/inspector'

const fixtureUrl = new URL('../../../test-vectors/cost-governance/task-reconciliation.json', import.meta.url)
const fixture = JSON.parse(await readFile(fixtureUrl, 'utf8'))
const pricing = new PricingProvider(undefined, [{
  cardId: 'DEV-01',
  model: 'dev-model',
  inputPerUnit: '2',
  outputPerUnit: '8',
  unitTokens: 1_000_000,
  cacheReadPerUnit: '0.5',
  cacheWritePerUnit: '4',
  aliases: ['dev-cache-model'],
  operations: ['chat'],
  source: 'synthetic-test-fixture',
  verification: 'synthetic',
}])
const assessed = pricing.assess('dev-model', { inputTokens: 1000, outputTokens: 100 }, {
  provider: 'mock-a', requestedModel: 'dev-model',
})
const partial = buildCostReconciliationReport(fixture.partialEvents, fixture.taskId)
const final = buildCostReconciliationReport([...fixture.partialEvents, ...fixture.lateEvents], fixture.taskId)
const replayed = buildCostReconciliationReport([...fixture.partialEvents, ...fixture.lateEvents, ...fixture.lateEvents], fixture.taskId)

for (const [report, expected] of [
  [partial, fixture.expectedPartial],
  [final, fixture.expectedFinal],
  [replayed, fixture.expectedFinal],
]) {
  for (const [key, value] of Object.entries(expected)) {
    if (report[key] !== value) throw new Error(`${key}: expected ${value}, got ${report[key]}`)
  }
}
if (assessed.amount !== '0.002800000000') throw new Error(`unexpected exact assessment: ${assessed.amount}`)

const unresolved = partial.attempts.find((attempt) => attempt.attemptId === 'trace-r6:1')
if (unresolved?.status !== 'unknown' || unresolved.amount !== null) {
  throw new Error(`A5 must remain visibly unresolved before correction: ${JSON.stringify(unresolved)}`)
}
if (replayed.knownModeledSubtotalUsd !== final.knownModeledSubtotalUsd) {
  throw new Error('replaying the late A5 event changed the known subtotal')
}

const retryAttempts = final.attempts.filter((attempt) => attempt.traceId === 'trace-r3')
console.log('DEV-01 rates are fictional USD per 1M tokens. Uncached input 2, cache reads 0.5, cache writes 4, output 8.')
console.log('These values are invented for this deterministic example.')
console.log(`Before correction, ${partial.requestCount} requests, ${partial.providerAttempts} provider attempts, ${partial.retries} retry, ${partial.localCacheHits} local cache hit, and ${partial.deniedBeforeDispatch} refusal before dispatch.`)
console.log(`Known modeled subtotal is ${partial.knownModeledSubtotalUsd} USD with ${partial.coverage.toUpperCase()} coverage.`)
console.log(`Unresolved attempt ${unresolved.attemptId} is A5. Reason ${unresolved.reason}.`)
console.log('R5 was refused because unlisted-model has no rate entry. It caused no provider dispatch or charge. Model price remains unresolved.')
console.log(`Retry attempt ${retryAttempts[0].attemptId} ended with ${retryAttempts[0].providerStatus} at ${retryAttempts[0].amount} USD. Attempt ${retryAttempts[1].attemptId} succeeded at ${retryAttempts[1].amount} USD.`)
console.log('Late A5 usage adds 0.000280000000 USD for 100 uncached input tokens and 10 output tokens.')
console.log(`Corrected modeled subtotal is ${final.knownModeledSubtotalUsd} USD with ${final.coverage.toUpperCase()} coverage.`)
console.log(`Replaying the same late event keeps the total at ${replayed.knownModeledSubtotalUsd} USD.`)
console.log(`Evidence boundaries remain. Independent provider bill status is ${final.independentBillStatus} and task correctness is ${final.taskCorrectness}.`)
