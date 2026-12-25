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

for (const [report, expected] of [[partial, fixture.expectedPartial], [final, fixture.expectedFinal]]) {
  for (const [key, value] of Object.entries(expected)) {
    if (report[key] !== value) throw new Error(`${key}: expected ${value}, got ${report[key]}`)
  }
}
if (assessed.amount !== '0.002800000000') throw new Error(`unexpected exact assessment: ${assessed.amount}`)

const retryAttempts = final.attempts.filter((attempt) => attempt.traceId === 'trace-r3')
console.log(`Exact modeled usage: ${assessed.amount} ${assessed.currency} (synthetic card)`)
console.log(`Pricing evidence: requested ${assessed.requestedModel} -> resolved ${assessed.model}, ${assessed.resolutionSource}, ${assessed.rateCardDigest}`)
console.log(`Rate components: ${assessed.rateComponents.map((part) => `${part.component}=${part.tokens} @ ${part.ratePerUnit}/${part.unitTokens}`).join(', ')}`)
console.log(`Policy evidence: ${final.deniedBeforeDispatch} request blocked before dispatch, therefore no provider attempt is charged for it`)
console.log(`Routing evidence: ${retryAttempts[0].provider} ${retryAttempts[0].providerStatus} -> ${retryAttempts[1].provider} ${retryAttempts[1].providerStatus}`)
console.log(`Observability: ${partial.coverage} at ${partial.knownModeledSubtotalUsd} USD -> ${final.coverage} at ${final.knownModeledSubtotalUsd} USD after late usage`)
console.log(`Evidence limits: independent bill ${final.independentBillStatus}, task correctness ${final.taskCorrectness}`)
