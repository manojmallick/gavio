// Show content-free task totals for an orchestrator and its worker calls.

import { BudgetExceededError, Gateway, PricingProvider } from 'gavio'
import { buildTaskRecords } from 'gavio/inspector'
import { InMemoryBudgetStore, budgetPolicyControl } from 'gavio/interceptors/governance'

const runId = 'demo-task-agent-budget'
const sessionId = 'demo-session-agent-budget'
const policy = {
  id: 'per-agent-task-total',
  scopeType: 'task_agent',
  window: 'total',
  limitUsd: 0.03,
  hardLimitAction: 'block',
}
const store = new InMemoryBudgetStore()
const pricing = new PricingProvider({ mock: [10, 0] })
const gateway = new Gateway({ devMode: true, inspect: true, model: 'mock', pricing })
  .use(budgetPolicyControl({ policy, store, estimatedRequestCostUsd: 0.02 }))

const root = await gateway.complete({
  messages: [{ role: 'user', content: 'Plan' }],
  agentId: 'planner',
  sessionId,
  metadata: { runId },
})
await gateway.complete({
  messages: [{ role: 'user', content: 'Code' }],
  agentId: 'coder',
  parentTraceId: root.traceId,
  sessionId,
  metadata: { runId },
})
await gateway.complete({
  messages: [{ role: 'user', content: 'Review' }],
  agentId: 'planner',
  parentTraceId: root.traceId,
  sessionId,
  metadata: { runId },
})
try {
  await gateway.complete({
    messages: [{ role: 'user', content: 'Finalize' }],
    agentId: 'planner',
    parentTraceId: root.traceId,
    sessionId,
    metadata: { runId },
  })
} catch (error) {
  if (!(error instanceof BudgetExceededError)) throw error
  console.log(`Planner's task budget blocked the final call: ${error.message}`)
}

console.log(`Planner spend: $${store.get(`task_agent:${runId}:planner|total`).toFixed(4)}`)
console.log(`Coder spend: $${store.get(`task_agent:${runId}:coder|total`).toFixed(4)}`)

const task = buildTaskRecords(gateway.inspector.buffer.list())[0]
console.log(JSON.stringify(task, null, 2))
const inspectorPort = await gateway.inspector.ready()
console.log(`\nInspector Tasks tab: http://127.0.0.1:${inspectorPort}`)
process.stdin.resume()
process.stdin.once('data', async () => {
  await gateway.inspector.close()
  process.exit(0)
})
