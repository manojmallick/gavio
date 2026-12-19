// Show content-free task totals for an orchestrator and its worker calls.

import { Gateway } from 'gavio'
import { buildTaskRecords } from 'gavio/inspector'

const gateway = new Gateway({ devMode: true, inspect: true })
const runId = 'demo-task-31'
const sessionId = 'demo-session-31'

const root = await gateway.complete({
  messages: [{ role: 'user', content: 'Plan a short market research task.' }],
  agentId: 'planner',
  sessionId,
  metadata: { runId },
})
for (const [agentId, content] of [
  ['researcher', 'Find three public market signals.'],
  ['writer', 'Summarize the research signals.'],
]) {
  await gateway.complete({
    messages: [{ role: 'user', content }],
    agentId,
    parentTraceId: root.traceId,
    sessionId,
    metadata: { runId },
  })
}

const task = buildTaskRecords(gateway.inspector.buffer.list())[0]
console.log(JSON.stringify(task, null, 2))
const inspectorPort = await gateway.inspector.ready()
console.log(`\nInspector Tasks tab: http://127.0.0.1:${inspectorPort}`)
process.stdin.resume()
process.stdin.once('data', async () => {
  await gateway.inspector.close()
  process.exit(0)
})
