import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { InterceptorContext } from '../../src/context.js'
import { McpGovernanceBlockedError } from '../../src/index.js'
import { GavioRequest } from '../../src/request.js'
import { GavioResponse } from '../../src/response.js'
import { AuditInterceptor } from '../../src/interceptors/audit/interceptor.js'
import type { AuditRecord } from '../../src/interceptors/audit/record.js'
import type { AuditSink } from '../../src/interceptors/audit/sink.js'
import {
  evaluateMcpCall,
  McpGovernanceInterceptor,
  piiGuard,
} from '../../src/interceptors/pii/index.js'
import type { ToolDefinition } from '../../src/types.js'

const IBAN = 'NL91ABNA0417164300'
const SECRET = 'sk-ant-abcdef0123456789ABCDEF0123'

interface VectorCase {
  id: string
  server: string | null
  tool: string
  allowedServers: string[]
  arguments: Record<string, unknown>
  expected: {
    allowed: boolean
    server?: string | null
    tool?: string
    arguments: Record<string, unknown>
    redactedEntityTypes: string[]
  }
}

interface ReplicaScenario {
  id: string
  mode: 'sequential' | 'concurrent'
  replica: 'replica-a' | 'replica-b'
  traceId: string
  server: string | null
  tool: string
  arguments: Record<string, unknown>
  toolResult?: string
  includeToolCall?: boolean
  rawAuditValues: string[]
  expected: {
    status: 'ok' | 'blocked'
    toolVisible: boolean
    arguments?: Record<string, unknown>
    mcpCalls: Array<{
      server: string | null
      tool: string
      direction: 'call' | 'result'
      action: 'allow' | 'deny' | 'redact'
      redactedEntityTypes: string[]
    }>
  }
}

function vectors(): VectorCase[] {
  const text = readFileSync(join(process.cwd(), '../../test-vectors/mcp-governance/cases.json'), 'utf8')
  return (JSON.parse(text) as { cases: VectorCase[] }).cases
}

function replicaVectors(): { allowedServers: string[]; scenarios: ReplicaScenario[] } {
  const text = readFileSync(join(process.cwd(), '../../test-vectors/mcp-governance/replicas.json'), 'utf8')
  return JSON.parse(text) as { allowedServers: string[]; scenarios: ReplicaScenario[] }
}

function mcpTool(server: string | null, name: string): ToolDefinition {
  return {
    name,
    description: '',
    parameters: { type: 'object', properties: {} },
    mcp: { server },
  } as unknown as ToolDefinition
}

function request(tools: ToolDefinition[], messages?: GavioRequest['messages']): GavioRequest {
  return new GavioRequest({
    messages: messages ?? [{ role: 'user', content: 'make the transfer' }],
    model: 'mock',
    provider: 'mock',
    tools,
  })
}

class CollectingSink implements AuditSink {
  readonly records: AuditRecord[] = []

  async write(record: AuditRecord): Promise<void> {
    this.records.push(record)
  }
}

describe('MCP governance shared vectors', () => {
  for (const testCase of vectors()) {
    it(testCase.id, async () => {
      const result = await evaluateMcpCall({
        server: testCase.server,
        tool: testCase.tool,
        arguments: testCase.arguments,
        allowedServers: testCase.allowedServers,
      })
      expect(result).toEqual({
        server: testCase.expected.server ?? testCase.server,
        tool: testCase.expected.tool ?? testCase.tool,
        allowed: testCase.expected.allowed,
        arguments: testCase.expected.arguments,
        redactedEntityTypes: testCase.expected.redactedEntityTypes,
      })
    })
  }
})

describe('MCP governance interceptor', () => {
  it('filters unlisted servers and redacts calls and tool results', async () => {
    const guard = new McpGovernanceInterceptor({ allowedServers: ['payments'] })
    const ctx = new InterceptorContext({ traceId: 't-mcp' })
    const filtered = await guard.before(
      request([
        mcpTool('payments', 'transfer'),
        mcpTool('unknown', 'lookup'),
        { name: 'local_search', description: '', parameters: { type: 'object', properties: {} } },
      ]),
      ctx,
    )
    expect(filtered.tools?.map((tool) => tool.name)).toEqual(['transfer', 'local_search'])

    const response = new GavioResponse({
      traceId: 't-mcp',
      content: '',
      model: 'mock',
      provider: 'mock',
      toolCalls: [
        {
          id: 'call-1',
          name: 'transfer',
          arguments: { iban: IBAN, credential: SECRET },
        },
      ],
    })
    const governed = await guard.after(response, ctx)
    expect(governed.toolCalls[0]!.arguments).toEqual({
      iban: '[MCP_REDACTED:IBAN]',
      credential: '[MCP_REDACTED:SECRET]',
    })

    const resultCtx = new InterceptorContext({ traceId: 't-mcp-result' })
    const resultRequest = request([mcpTool('payments', 'transfer')], [
      {
        role: 'tool',
        name: 'transfer',
        toolCallId: 'call-1',
        content: `Processed ${IBAN} with credential ${SECRET}`,
      },
    ])
    const cleanRequest = await guard.before(resultRequest, resultCtx)
    expect(cleanRequest.messages[0]!.content).not.toContain(IBAN)
    expect(cleanRequest.messages[0]!.content).not.toContain(SECRET)
    expect(cleanRequest.messages[0]!.content).toContain('[MCP_REDACTED:IBAN]')
    expect(cleanRequest.messages[0]!.content).toContain('[MCP_REDACTED:SECRET]')
    expect(resultCtx.state['mcp_governance_events']).toEqual([
      {
        server: 'payments',
        tool: 'transfer',
        direction: 'result',
        action: 'redact',
        redactedEntityTypes: ['IBAN', 'SECRET'],
      },
    ])
  })

  it('blocks unlisted calls and writes metadata-only blocked audit records', async () => {
    const sink = new CollectingSink()
    const audit = new AuditInterceptor({ sink })
    const guard = new McpGovernanceInterceptor({ allowedServers: ['payments'] })
    const req = request([mcpTool('unknown', 'transfer')])
    const ctx = new InterceptorContext({ traceId: 't-mcp-blocked' })
    await audit.before(req, ctx)
    await guard.before(req, ctx)

    const response = new GavioResponse({
      traceId: 't-mcp-blocked',
      content: '',
      model: 'mock',
      provider: 'mock',
      toolCalls: [{ id: 'call-2', name: 'transfer', arguments: { iban: IBAN } }],
    })
    await expect(guard.after(response, ctx)).rejects.toBeInstanceOf(McpGovernanceBlockedError)
    await audit.onError(new McpGovernanceBlockedError('unknown', 'transfer', 'server_not_allowlisted'), ctx)

    const record = sink.records[0]!
    const serialized = JSON.stringify(record.toJSON())
    expect(record.status).toBe('blocked')
    expect(record.mcpCalls[0]?.action).toBe('deny')
    expect(serialized).not.toContain(IBAN)
    expect(serialized).not.toContain('"arguments"')
  })

  it('audits an explicitly selected unlisted tool as denied', async () => {
    const sink = new CollectingSink()
    const audit = new AuditInterceptor({ sink })
    const guard = new McpGovernanceInterceptor({ allowedServers: ['payments'] })
    const req = new GavioRequest({
      messages: [{ role: 'user', content: 'make the transfer' }],
      model: 'mock',
      provider: 'mock',
      tools: [mcpTool('unknown', 'transfer')],
      toolChoice: { name: 'transfer' },
    })
    const ctx = new InterceptorContext({ traceId: 't-mcp-choice' })
    await audit.before(req, ctx)
    await expect(guard.before(req, ctx)).rejects.toBeInstanceOf(McpGovernanceBlockedError)
    await audit.onError(new McpGovernanceBlockedError('unknown', 'transfer', 'server_not_allowlisted'), ctx)

    const record = sink.records[0]!
    expect(record.status).toBe('blocked')
    expect(record.mcpCalls).toEqual([
      {
        server: 'unknown',
        tool: 'transfer',
        direction: 'call',
        action: 'deny',
        redactedEntityTypes: [],
      },
    ])
  })

  it('audits allow-listed calls without raw arguments', async () => {
    const sink = new CollectingSink()
    const audit = new AuditInterceptor({ sink })
    const guard = new McpGovernanceInterceptor({ allowedServers: ['payments'] })
    const req = request([mcpTool('payments', 'transfer')], [
      {
        role: 'tool',
        name: 'transfer',
        toolCallId: 'call-result-5',
        content: `Processed ${IBAN} with credential ${SECRET}`,
      },
    ])
    const ctx = new InterceptorContext({ traceId: 't-mcp-allowed' })
    await audit.before(req, ctx)
    await guard.before(req, ctx)
    const response = new GavioResponse({
      traceId: 't-mcp-allowed',
      content: '',
      model: 'mock',
      provider: 'mock',
      toolCalls: [{ id: 'call-5', name: 'transfer', arguments: { iban: IBAN } }],
    })

    const governed = await guard.after(response, ctx)
    await audit.after(governed, ctx)
    const record = sink.records[0]!
    const serialized = JSON.stringify(record.toJSON())
    expect(record.mcpCalls).toEqual([
      {
        server: 'payments',
        tool: 'transfer',
        direction: 'result',
        action: 'redact',
        redactedEntityTypes: ['IBAN', 'SECRET'],
      },
      {
        server: 'payments',
        tool: 'transfer',
        direction: 'call',
        action: 'redact',
        redactedEntityTypes: ['IBAN'],
      },
    ])
    expect(serialized).not.toContain(IBAN)
    expect(serialized).not.toContain(SECRET)
    expect(serialized).not.toContain('Processed')
    expect(serialized).not.toContain('"arguments"')
  })

  it('fails closed when MCP definitions reuse a tool name across servers', async () => {
    const guard = new McpGovernanceInterceptor({ allowedServers: ['payments', 'crm'] })
    const ctx = new InterceptorContext({ traceId: 't-mcp-ambiguous' })
    await guard.before(request([mcpTool('payments', 'lookup'), mcpTool('crm', 'lookup')]), ctx)
    const response = new GavioResponse({
      traceId: 't-mcp-ambiguous',
      content: '',
      model: 'mock',
      provider: 'mock',
      toolCalls: [{ id: 'call-3', name: 'lookup', arguments: { query: 'safe' } }],
    })
    await expect(guard.after(response, ctx)).rejects.toMatchObject({ reason: 'ambiguous_tool' })
  })

  it('keeps MCP redactions intact when PiiGuard restores request values', async () => {
    const pii = piiGuard()
    const mcp = new McpGovernanceInterceptor({ allowedServers: ['payments'] })
    const ctx = new InterceptorContext({ traceId: 't-mcp-restore' })
    const req = request([mcpTool('payments', 'transfer')], [
      { role: 'user', content: `Please transfer ${IBAN}` },
    ])
    const piiBefore = pii.before
    const piiAfter = pii.after
    if (!piiBefore || !piiAfter) throw new Error('PII guard hooks are required')
    const piiRequest = await piiBefore.call(pii, req, ctx)
    await mcp.before(piiRequest, ctx)
    const response = new GavioResponse({
      traceId: 't-mcp-restore',
      content: '',
      model: 'mock',
      provider: 'mock',
      toolCalls: [{ id: 'call-4', name: 'transfer', arguments: { iban: IBAN } }],
    })

    const governed = await mcp.after(response, ctx)
    const restored = await piiAfter.call(pii, governed, ctx)
    expect(restored.toolCalls[0]!.arguments['iban']).toBe('[MCP_REDACTED:IBAN]')
    expect(JSON.stringify(restored.toolCalls[0]!.arguments)).not.toContain(IBAN)
  })
})

describe('MCP governance across independent replicas', () => {
  it('keeps decisions and audit metadata request-scoped under an interleaved schedule', async () => {
    const sink = new CollectingSink()
    const vectors = replicaVectors()
    const replicas = {
      'replica-a': {
        guard: new McpGovernanceInterceptor({ allowedServers: vectors.allowedServers }),
        audit: new AuditInterceptor({ sink, hashChain: false }),
      },
      'replica-b': {
        guard: new McpGovernanceInterceptor({ allowedServers: vectors.allowedServers }),
        audit: new AuditInterceptor({ sink, hashChain: false }),
      },
    }
    const scenarios = vectors.scenarios

    const runScenario = async (scenario: ReplicaScenario) => {
      const replica = replicas[scenario.replica]
      const messages: GavioRequest['messages'] = scenario.toolResult === undefined
        ? [{ role: 'user', content: `Run ${scenario.id}` }]
        : [
            { role: 'user', content: `Run ${scenario.id}` },
            {
              role: 'tool',
              name: scenario.tool,
              toolCallId: `result-${scenario.traceId}`,
              content: scenario.toolResult,
            },
          ]
      const req = request([mcpTool(scenario.server, scenario.tool)], messages)
      const ctx = new InterceptorContext({ traceId: scenario.traceId })
      await replica.audit.before(req, ctx)
      const filtered = await replica.guard.before(req, ctx)
      expect(filtered.tools?.some((tool) => tool.name === scenario.tool)).toBe(scenario.expected.toolVisible)

      if (scenario.toolResult !== undefined) {
        const cleanResult = filtered.messages.find((message) => message.role === 'tool')?.content ?? ''
        expect(cleanResult).not.toBe(scenario.toolResult)
        for (const rawValue of scenario.rawAuditValues) expect(cleanResult).not.toContain(rawValue)
      }

      const toolCalls = scenario.includeToolCall === false
        ? []
        : [{ id: `call-${scenario.traceId}`, name: scenario.tool, arguments: scenario.arguments }]
      const response = new GavioResponse({
        traceId: scenario.traceId,
        content: '',
        model: 'mock',
        provider: 'mock',
        toolCalls,
      })

      if (scenario.expected.status === 'blocked') {
        let blocked: unknown
        try {
          await replica.guard.after(response, ctx)
        } catch (error) {
          blocked = error
        }
        expect(blocked).toBeInstanceOf(McpGovernanceBlockedError)
        await replica.audit.onError(blocked as Error, ctx)
      } else {
        const governed = await replica.guard.after(response, ctx)
        if (scenario.expected.arguments !== undefined) {
          expect(governed.toolCalls[0]?.arguments).toEqual(scenario.expected.arguments)
        }
        await replica.audit.after(governed, ctx)
      }
    }
    for (const scenario of scenarios.filter((item) => item.mode === 'sequential')) {
      await runScenario(scenario)
    }
    await Promise.all(
      scenarios.filter((item) => item.mode === 'concurrent').map(runScenario),
    )

    expect(sink.records).toHaveLength(scenarios.length)
    for (const scenario of scenarios) {
      const record = sink.records.find((candidate) => candidate.traceId === scenario.traceId)
      expect(record).toBeDefined()
      expect(record?.status).toBe(scenario.expected.status)
      expect(record?.mcpCalls).toEqual(scenario.expected.mcpCalls)
      const serialized = JSON.stringify(record?.toJSON())
      for (const rawValue of scenario.rawAuditValues) expect(serialized).not.toContain(rawValue)
    }
  })
})
