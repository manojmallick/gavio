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

function vectors(): VectorCase[] {
  const text = readFileSync(join(process.cwd(), '../../test-vectors/mcp-governance/cases.json'), 'utf8')
  return (JSON.parse(text) as { cases: VectorCase[] }).cases
}

function mcpTool(server: string, name: string): ToolDefinition {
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
