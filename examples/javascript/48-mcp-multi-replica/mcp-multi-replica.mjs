// Offline demonstration of request-scoped MCP governance across replicas.

import { GavioRequest, GavioResponse, InterceptorContext, McpGovernanceBlockedError } from 'gavio'
import { AuditInterceptor } from 'gavio/interceptors/audit'
import { McpGovernanceInterceptor } from 'gavio/interceptors/pii'

const IBAN = 'NL91ABNA0417164300'
const SECRET = 'sk-ant-abcdef0123456789ABCDEF0123'

class CollectingSink {
  records = []

  async write(record) {
    this.records.push(record)
  }
}

class Replica {
  constructor(name, sink) {
    this.name = name
    this.guard = new McpGovernanceInterceptor({ allowedServers: ['payments'] })
    this.audit = new AuditInterceptor({ sink, hashChain: false })
  }
}

async function runRequest(replica, sink, scenario) {
  const tool = {
    name: scenario.tool,
    description: '',
    parameters: { type: 'object', properties: {} },
    mcp: { server: scenario.server },
  }
  const request = new GavioRequest({
    traceId: scenario.traceId,
    messages: [{ role: 'user', content: 'Process this scripted request.' }],
    model: 'mock',
    provider: 'mock',
    tools: [tool],
  })
  const ctx = new InterceptorContext({ traceId: scenario.traceId })
  await replica.audit.before(request, ctx)
  const filtered = await replica.guard.before(request, ctx)
  const visibleTools = filtered.tools?.map((definition) => definition.name) ?? []
  if (JSON.stringify(visibleTools) !== JSON.stringify(scenario.visibleTools)) {
    throw new Error(`${scenario.traceId}: unexpected visible tools`)
  }

  const response = new GavioResponse({
    traceId: scenario.traceId,
    content: '',
    model: 'mock',
    provider: 'mock',
    toolCalls: [{ id: `call-${scenario.traceId}`, name: scenario.tool, arguments: scenario.arguments }],
  })
  let governed
  try {
    governed = await replica.guard.after(response, ctx)
  } catch (error) {
    if (!(error instanceof McpGovernanceBlockedError)) throw error
    await replica.audit.onError(error, ctx)
  }
  if (governed) await replica.audit.after(governed, ctx)

  const record = sink.records.find((item) => item.traceId === scenario.traceId)
  if (!record) throw new Error(`${scenario.traceId}: audit record missing`)
  return {
    replica: replica.name,
    traceId: scenario.traceId,
    status: record.status,
    mcpCalls: record.mcpCalls,
    ...(record.status === 'ok' ? { arguments: governed.toolCalls[0].arguments } : {}),
  }
}

const sink = new CollectingSink()
const replicas = {
  'replica-a': new Replica('replica-a', sink),
  'replica-b': new Replica('replica-b', sink),
}
const scenarios = [
  {
    mode: 'sequential',
    replica: 'replica-a',
    traceId: 'replica-a-sensitive',
    server: 'payments',
    tool: 'transfer',
    arguments: { iban: IBAN, credential: SECRET },
    visibleTools: ['transfer'],
  },
  {
    mode: 'concurrent',
    replica: 'replica-b',
    traceId: 'replica-b-clean',
    server: 'payments',
    tool: 'transfer',
    arguments: { memo: 'invoice 82' },
    visibleTools: ['transfer'],
  },
  {
    mode: 'sequential',
    replica: 'replica-a',
    traceId: 'replica-a-denied',
    server: 'unknown',
    tool: 'transfer',
    arguments: { contact: 'ops@example.com' },
    visibleTools: [],
  },
  {
    mode: 'sequential',
    replica: 'replica-a',
    traceId: 'replica-a-after-denial',
    server: 'payments',
    tool: 'transfer',
    arguments: { memo: 'invoice 83' },
    visibleTools: ['transfer'],
  },
]
const results = []
for (const scenario of scenarios.filter((item) => item.mode === 'sequential')) {
  results.push(await runRequest(replicas[scenario.replica], sink, scenario))
}
results.push(...await Promise.all(scenarios
  .filter((item) => item.mode === 'concurrent')
  .map((scenario) => runRequest(replicas[scenario.replica], sink, scenario))))
console.log(JSON.stringify(results, null, 2))
