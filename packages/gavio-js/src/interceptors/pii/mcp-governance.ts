/** Opt-in MCP server allow-list and sensitive-data guard (F-TOOL-09). */

import type { InterceptorContext } from '../../context.js'
import { McpGovernanceBlockedError } from '../../errors.js'
import type { GavioRequest } from '../../request.js'
import type { GavioResponse } from '../../response.js'
import { ToolCall } from '../../types.js'
import type { Message, ToolDefinition } from '../../types.js'
import type { Interceptor } from '../base.js'
import { resolveOverlaps } from './guard.js'
import { ScanContext } from './context.js'
import type { PiiMatch } from './match.js'
import type { PiiScanner } from './scanner.js'
import { defaultScanners } from './scanners/index.js'

const EVENTS_KEY = 'mcp_governance_events'
const BLOCKED_KEY = 'mcp_governance_blocked'
const DEFINITIONS_KEY = 'mcp_governance_definitions'

interface McpTarget {
  server: string | null
  tool: string
  allowed: boolean
}

export interface McpCallEvaluation {
  server: string | null
  tool: string
  allowed: boolean
  arguments: Record<string, unknown>
  redactedEntityTypes: string[]
}

export interface McpGovernanceOptions {
  allowedServers: Iterable<string>
  scanners?: PiiScanner[]
  language?: string
  locale?: string
}

function mcpMetadata(value: Record<string, unknown>): { isMcp: boolean; metadata: Record<string, unknown> } {
  for (const key of ['mcp', 'mcp_metadata', 'mcpMetadata']) {
    if (Object.hasOwn(value, key)) {
      const metadata = value[key]
      return {
        isMcp: true,
        metadata:
          metadata !== null && typeof metadata === 'object' && !Array.isArray(metadata)
            ? (metadata as Record<string, unknown>)
            : {},
      }
    }
  }
  return { isMcp: false, metadata: {} }
}

function targetFrom(value: Record<string, unknown>): { isMcp: boolean; target: McpTarget | null } {
  const { isMcp, metadata } = mcpMetadata(value)
  if (!isMcp) return { isMcp: false, target: null }
  const serverValue = metadata['server']
  const toolValue = metadata['tool'] ?? value['name'] ?? value['tool']
  const server = typeof serverValue === 'string' && serverValue.trim() ? serverValue.trim() : null
  const tool = typeof toolValue === 'string' && toolValue.trim() ? toolValue.trim() : 'unknown'
  return { isMcp: true, target: { server, tool, allowed: false } }
}

async function redactText(
  text: string,
  scanners: PiiScanner[],
  scanContext: ScanContext,
): Promise<{ value: string; entityTypes: string[] }> {
  const raw: PiiMatch[] = []
  const orderedScanners = [...scanners].sort((a, b) => (a.tier ?? 1) - (b.tier ?? 1))
  for (const scanner of orderedScanners) raw.push(...(await scanner.scan(text, scanContext)))
  const matches = resolveOverlaps(raw)
  let value = text
  for (const match of [...matches].sort((a, b) => b.start - a.start)) {
    value = value.slice(0, match.start) + `[MCP_REDACTED:${match.entityType}]` + value.slice(match.end)
  }
  return { value, entityTypes: [...new Set(matches.map((match) => match.entityType))].sort() }
}

async function redactValue(
  value: unknown,
  scanners: PiiScanner[],
  scanContext: ScanContext,
): Promise<{ value: unknown; entityTypes: string[] }> {
  if (typeof value === 'string') return redactText(value, scanners, scanContext)
  if (typeof value === 'number' && Number.isInteger(value)) {
    const result = await redactText(String(value), scanners, scanContext)
    return { value: result.entityTypes.length > 0 ? result.value : value, entityTypes: result.entityTypes }
  }
  if (Array.isArray(value)) {
    const output: unknown[] = []
    const types = new Set<string>()
    for (const item of value) {
      const result = await redactValue(item, scanners, scanContext)
      output.push(result.value)
      for (const type of result.entityTypes) types.add(type)
    }
    return { value: output, entityTypes: [...types].sort() }
  }
  if (value !== null && typeof value === 'object') {
    const output: Record<string, unknown> = {}
    const types = new Set<string>()
    for (const [key, item] of Object.entries(value as Record<string, unknown>)) {
      const result = await redactValue(item, scanners, scanContext)
      output[key] = result.value
      for (const type of result.entityTypes) types.add(type)
    }
    return { value: output, entityTypes: [...types].sort() }
  }
  return { value, entityTypes: [] }
}

/** Return the deterministic allow-list decision and a redacted argument object. */
export async function evaluateMcpCall(
  input: {
    server: string | null
    tool: string
    arguments: Record<string, unknown>
    allowedServers: Iterable<string>
    scanners?: PiiScanner[]
  },
): Promise<McpCallEvaluation> {
  const allowedServers = new Set(
    [...input.allowedServers].map((server) => server.trim()).filter(Boolean),
  )
  const server = input.server?.trim() || null
  const tool = input.tool.trim() || 'unknown'
  const result = await redactValue(
    input.arguments,
    input.scanners ?? defaultScanners(),
    new ScanContext('en', 'NL'),
  )
  return {
    server,
    tool,
    allowed: Boolean(server && allowedServers.has(server)),
    arguments: result.value as Record<string, unknown>,
    redactedEntityTypes: result.entityTypes,
  }
}

/**
 * Filters MCP tool declarations and redacts MCP calls/results at the gateway boundary.
 * MCP definitions must carry `mcp.server`; the interceptor never opens a transport.
 */
export class McpGovernanceInterceptor implements Interceptor {
  readonly name = 'mcp_governance'
  readonly dryRunSafe = true

  private readonly allowedServers: Set<string>
  private readonly scanners: PiiScanner[]
  private readonly language: string
  private readonly locale: string

  constructor(options: McpGovernanceOptions) {
    this.allowedServers = new Set([...options.allowedServers].map((server) => server.trim()).filter(Boolean))
    this.scanners = options.scanners ?? defaultScanners()
    this.language = options.language ?? 'en'
    this.locale = options.locale ?? 'NL'
  }

  async before(request: GavioRequest, ctx: InterceptorContext): Promise<GavioRequest> {
    const definitions: Record<string, McpTarget[]> = {}
    const filtered: ToolDefinition[] = []
    for (const definition of request.tools ?? []) {
      const { isMcp, target } = targetFrom(definition as Record<string, unknown>)
      if (!isMcp || target === null) {
        filtered.push(definition)
        continue
      }
      target.allowed = Boolean(target.server && this.allowedServers.has(target.server))
      definitions[definition.name] ??= []
      definitions[definition.name]!.push(target)
      if (target.allowed) filtered.push(definition)
    }
    ctx.state[DEFINITIONS_KEY] = definitions
    if (!Array.isArray(ctx.state[EVENTS_KEY])) ctx.state[EVENTS_KEY] = []

    const callTargets = this.runtimeCallTargets(ctx.tools)
    const messages: Message[] = []
    const piiTypes = new Set<string>()
    for (const message of request.messages) {
      if (message.role !== 'tool') {
        messages.push(message)
        continue
      }
      let target = typeof message.name === 'string' ? definitions[message.name]?.[0] : undefined
      const namedTargets = typeof message.name === 'string' ? definitions[message.name] : undefined
      if (namedTargets && namedTargets.length > 1) {
        const ambiguous = namedTargets[0]!
        this.record(ctx, ambiguous, 'result', 'deny', [])
        this.block(ctx, ambiguous.server, ambiguous.tool, 'ambiguous_tool')
      }
      const callId = message.toolCallId ?? message.tool_call_id
      if (!target && typeof callId === 'string') target = callTargets.get(callId)
      if (target && !target.allowed) {
        this.record(ctx, target, 'result', 'deny', [])
        this.block(ctx, target.server, target.tool, 'server_not_allowlisted')
      }
      const scan = await redactValue(message.content, this.scanners, this.newScanContext())
      for (const type of scan.entityTypes) piiTypes.add(type)
      if (target && scan.entityTypes.length > 0) this.record(ctx, target, 'result', 'redact', scan.entityTypes)
      messages.push(scan.entityTypes.length > 0 ? { ...message, content: String(scan.value) } : message)
    }
    if (piiTypes.size > 0) ctx.recordPii([...piiTypes].sort())

    if (typeof request.toolChoice === 'object' && request.toolChoice !== null) {
      const targets = definitions[request.toolChoice.name]
      if (targets && !this.targetsAllowed(targets)) {
        const target = targets[0]!
        this.record(ctx, target, 'call', 'deny', [])
        this.block(
          ctx,
          target.server,
          target.tool,
          targets.length > 1 ? 'ambiguous_tool' : 'server_not_allowlisted',
        )
      }
    }
    if (request.toolChoice === 'required' && request.tools?.length && filtered.length === 0) {
      const target = Object.values(definitions).flat()[0]
      if (target) this.record(ctx, target, 'call', 'deny', [])
      this.block(ctx, target?.server ?? null, target?.tool ?? 'unknown', 'no_allowed_tools')
    }

    const copied = request.copyWithMessages(messages)
    if (request.tools !== null) copied.tools = filtered
    return copied
  }

  async after(response: GavioResponse, ctx: InterceptorContext): Promise<GavioResponse> {
    const definitions = (ctx.state[DEFINITIONS_KEY] as Record<string, McpTarget[]> | undefined) ?? {}
    if (Object.keys(definitions).length === 0 || response.toolCalls.length === 0) return response

    const toolCalls: ToolCall[] = []
    const allTypes = new Set<string>()
    for (const call of response.toolCalls) {
      const targets = definitions[call.name]
      if (!targets) {
        toolCalls.push(call)
        continue
      }
      const target = targets[0]!
      const result = await redactValue(call.arguments, this.scanners, this.newScanContext())
      for (const type of result.entityTypes) allTypes.add(type)
      if (!this.targetsAllowed(targets)) {
        this.record(ctx, target, 'call', 'deny', result.entityTypes)
        this.block(ctx, target.server, target.tool, targets.length > 1 ? 'ambiguous_tool' : 'server_not_allowlisted')
      }
      this.record(ctx, target, 'call', result.entityTypes.length > 0 ? 'redact' : 'allow', result.entityTypes)
      toolCalls.push(new ToolCall({ id: call.id, name: call.name, arguments: result.value as Record<string, unknown> }))
    }
    if (allTypes.size > 0) ctx.recordPii([...allTypes].sort())
    return response.copyWith({ toolCalls })
  }

  private runtimeCallTargets(tools: Record<string, unknown>): Map<string, McpTarget> {
    const targets = new Map<string, McpTarget>()
    const calls = tools['calls']
    if (!Array.isArray(calls)) return targets
    for (const call of calls) {
      if (call === null || typeof call !== 'object' || Array.isArray(call)) continue
      const value = call as Record<string, unknown>
      const callId = value['id'] ?? value['toolCallId'] ?? value['tool_call_id']
      const { isMcp, target } = targetFrom(value)
      if (isMcp && target && typeof callId === 'string') {
        target.allowed = Boolean(target.server && this.allowedServers.has(target.server))
        targets.set(callId, target)
      }
    }
    return targets
  }

  private newScanContext(): ScanContext {
    return new ScanContext(this.language, this.locale)
  }

  private targetsAllowed(targets: McpTarget[]): boolean {
    return targets.length === 1 && targets[0]!.allowed
  }

  private record(
    ctx: InterceptorContext,
    target: McpTarget,
    direction: 'call' | 'result',
    action: 'allow' | 'deny' | 'redact',
    entityTypes: string[],
  ): void {
    const event = {
      server: target.server,
      tool: target.tool,
      direction,
      action,
      redactedEntityTypes: [...new Set(entityTypes)].sort(),
    }
    const events = ctx.state[EVENTS_KEY] as Record<string, unknown>[]
    events.push(event)
    ctx.inspect('mcp_governance', event)
  }

  private block(ctx: InterceptorContext, server: string | null, tool: string, reason: string): never {
    ctx.state[BLOCKED_KEY] = true
    throw new McpGovernanceBlockedError(server, tool, reason)
  }
}
