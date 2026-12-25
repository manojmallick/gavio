// Offline process-local strict reservation example with a synthetic rate card.

import { Gateway, PricingProvider } from 'gavio'
import { StrictBudgetPolicy, InMemoryStrictBudgetStore } from 'gavio/interceptors/governance'
import { mockProvider } from 'gavio/providers'

const limits = [{ scope: 'tenant:demo', capUsd: '1.00' }]
const store = new InMemoryStrictBudgetStore()
const results = await Promise.all(Array.from({ length: 8 }, async (_, index) => {
  await Promise.resolve()
  const reservationId = `race-${index}`
  return { reservationId, result: store.reserve(reservationId, limits, '0.30') }
}))
const accepted = results.filter(({ result }) => result.accepted).map(({ reservationId }) => reservationId)
if (accepted.length !== 3) throw new Error(`expected 3 admissions, got ${accepted.length}`)
if (store.totals('tenant:demo').reservedUsd !== '0.900000000000') {
  throw new Error('incorrect reserved subtotal')
}
for (const reservationId of accepted) store.settle(reservationId, '0.20')
if (store.totals('tenant:demo').settledUsd !== '0.600000000000') {
  throw new Error('incorrect settled subtotal')
}
if (!store.reserve('race-after-settlement', limits, '0.30').accepted) {
  throw new Error('a new request should fit after settlement')
}

const pricing = new PricingProvider(undefined, [{
  cardId: 'DEV-STRICT-01',
  model: 'bounded-chat',
  inputPerUnit: '1',
  outputPerUnit: '1',
  unitTokens: 1_000_000,
  source: 'synthetic-test-fixture',
  verification: 'synthetic',
}])
const gatewayStore = new InMemoryStrictBudgetStore()
const strict = new StrictBudgetPolicy({
  policyId: 'strict-dev-01',
  resolveAdmission(request) {
    const fixedPrompt = request.messages.length === 1
      && request.messages[0]?.role === 'user'
      && request.messages[0]?.content === 'bounded offline request'
    if (request.model !== 'bounded-chat' || !fixedPrompt || request.images.length > 0
      || request.maxTokens > 1024 || (request.tools?.length ?? 0) > 0) {
      throw new Error('request falls outside the demonstrated bounded operation')
    }
    return {
      limits: [{ scope: 'tenant:demo-gateway', capUsd: '0.50' }],
      requestUpperBoundUsd: '0.01',
    }
  },
  resolveActualUsd(request, response) {
    // Fixed synthetic provider usage keeps output identical across SDK tokenizers.
    const assessment = pricing.assess(response.model, { inputTokens: 10, outputTokens: 5 }, {
      provider: response.provider, requestedModel: request.model,
    })
    return assessment.status === 'priced' || assessment.status === 'free' ? assessment.amountUsd : null
  },
  store: gatewayStore,
})
const gateway = new Gateway({
  adapter: mockProvider({ pricing }),
  model: 'bounded-chat',
}).use(strict)
const response = await gateway.complete({
  messages: [{ role: 'user', content: 'bounded offline request' }],
  model: 'bounded-chat',
  options: { maxTokens: 1024 },
})
const gatewayTotals = gatewayStore.totals('tenant:demo-gateway')
if (gatewayTotals.reservedUsd !== '0.000000000000') throw new Error('successful usage was not settled')

console.log(`Concurrent admission: ${accepted.length} of 8 attempts at USD 0.30`)
console.log(`After settlement: USD ${store.totals('tenant:demo').settledUsd} settled`)
console.log(`Gateway mock response: ${response.content}`)
console.log(`Modeled settlement: USD ${gatewayTotals.settledUsd} from DEV-STRICT-01`)
console.log('Guarantee scope: one in-memory store instance, synthetic card, no provider bill')
