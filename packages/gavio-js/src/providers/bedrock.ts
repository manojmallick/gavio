/** Dependency-free AWS Bedrock Converse adapter using bearer API keys. */

import { ConfigurationError, ProviderUnavailableError } from '../errors.js'
import type { EndpointRegion } from '../residency.js'
import type { PricingProvider } from '../pricing.js'
import type { GavioRequest } from '../request.js'
import type { GavioResponse } from '../response.js'
import { FinishReason, TokenUsage, ToolCall } from '../types.js'
import {
  ProviderCompletion,
  activeToolChoice,
  messageIsError,
  messageText,
  messageToolCallId,
  messageToolCalls,
  parseArguments,
  toolSpecs,
  type Wire,
} from '../tool-calling.js'
import { BaseProviderAdapter } from './base.js'
import { postJson } from './http.js'

const REGION_PREFIXES: Readonly<Record<string, string>> = {
  eu: 'eu', us: 'us', ap: 'apac', ca: 'ca', sa: 'sa', me: 'me', af: 'af',
}

export interface BedrockAdapterOptions {
  bearerToken?: string
  region?: string
  baseUrl?: string
  timeoutMs?: number
  pricing?: PricingProvider
}

export class BedrockAdapter extends BaseProviderAdapter {
  private readonly bearerToken: string | undefined
  readonly region: string | undefined
  private readonly baseUrl: string | undefined
  private readonly timeoutSeconds: number

  constructor(options: BedrockAdapterOptions = {}) {
    super(options.pricing)
    this.bearerToken = options.bearerToken ?? process.env['AWS_BEARER_TOKEN_BEDROCK']
    this.region = options.region ?? process.env['AWS_REGION'] ?? process.env['AWS_DEFAULT_REGION']
    this.baseUrl = options.baseUrl?.replace(/\/+$/, '')
    this.timeoutSeconds = (options.timeoutMs ?? 30_000) / 1000
  }

  get providerName(): string {
    return 'bedrock'
  }

  endpointRegionsFor(request: GavioRequest): readonly EndpointRegion[] {
    // A custom proxy/endpoint override does not prove where a request is processed.
    if (this.baseUrl !== undefined) return []
    const profile = profileId(request.model)
    if (profile !== null) {
      const prefix = profile.split('.', 1)[0]!.toLowerCase()
      if (prefix === 'global') return []
      if (['us', 'eu', 'apac', 'ca', 'sa', 'me', 'af'].includes(prefix)) {
        return [{ id: `bedrock-profile:${prefix}`, jurisdiction: prefix }]
      }
      return []
    }
    const arnRegion = modelArnRegion(request.model)
    if (arnRegion && this.region && arnRegion !== this.region.trim()) return []
    const modelRegion = arnRegion ?? this.region?.trim()
    if (!modelRegion) return []
    return [{ id: modelRegion, jurisdiction: regionJurisdiction(modelRegion) }]
  }

  url(model: string): string {
    const region = this.requireRegion()
    const base = this.baseUrl ?? `https://bedrock-runtime.${region}.amazonaws.com`
    return `${base}/model/${encodeURIComponent(model)}/converse`
  }

  headers(): Record<string, string> {
    if (!this.bearerToken) {
      throw new ConfigurationError(
        'AWS_BEARER_TOKEN_BEDROCK not set (pass bearerToken or set the env var)',
      )
    }
    this.requireRegion()
    return { Authorization: `Bearer ${this.bearerToken}`, Accept: 'application/json' }
  }

  private requireRegion(): string {
    if (!this.region?.trim()) {
      throw new ConfigurationError('AWS region not set (pass region or set AWS_REGION)')
    }
    return this.region.trim()
  }

  async complete(request: GavioRequest): Promise<GavioResponse> {
    if (request.images.length > 0) {
      throw new ConfigurationError('Bedrock Converse adapter does not support image inputs')
    }
    if (!request.model || request.model === 'mock') {
      throw new ConfigurationError('Bedrock requires an explicit model or inference profile ID')
    }
    if (request.model.includes(':prompt/')) {
      throw new ConfigurationError('Bedrock Prompt Management ARNs are not supported by this adapter')
    }
    const modelRegion = modelArnRegion(request.model)
    const isProfileArn = request.model.includes(':inference-profile/')
      || request.model.includes(':application-inference-profile/')
    if (modelRegion && !isProfileArn && modelRegion !== this.requireRegion()) {
      throw new ConfigurationError('Bedrock model ARN Region does not match the configured AWS Region')
    }
    const headers = this.headers()
    const payload = toProviderPayload(request)
    const started = performance.now()
    const data = await postJson(
      this.url(request.model), payload, headers, this.timeoutSeconds, request.signal, false,
    )
    return this.buildCompletionResponse(request, fromProviderResponse(data), started)
  }

  async healthCheck(): Promise<boolean> {
    return Boolean(this.bearerToken && this.region?.trim())
  }
}

export function toProviderPayload(request: GavioRequest): Wire {
  if (request.images.length > 0) {
    throw new ConfigurationError('Bedrock Converse adapter does not support image inputs')
  }
  if (request.model.includes(':prompt/')) {
    throw new ConfigurationError('Bedrock Prompt Management ARNs are not supported by this adapter')
  }
  const system: Array<{ text: string }> = []
  const messages: Wire[] = []
  for (const message of request.messages) {
    const role = String(message.role ?? '')
    const content = messageText(message)
    if (typeof content !== 'string') {
      throw new ConfigurationError('Bedrock Converse adapter supports text message content only')
    }
    if (role === 'system') {
      if (content) system.push({ text: content })
      continue
    }
    if (role === 'tool') {
      const toolUseId = messageToolCallId(message)
      if (!toolUseId) throw new ConfigurationError('Bedrock tool result requires a toolCallId')
      const result: Wire = { toolUseId, content: [{ text: content }] }
      if (messageIsError(message)) result['status'] = 'error'
      messages.push({ role: 'user', content: [{ toolResult: result }] })
      continue
    }
    if (role !== 'user' && role !== 'assistant') {
      throw new ConfigurationError(`Bedrock Converse does not support message role '${role}'`)
    }
    const blocks: Wire[] = []
    if (content) blocks.push({ text: content })
    if (role === 'assistant') {
      for (const call of messageToolCalls(message)) {
        blocks.push({ toolUse: { toolUseId: call.id, name: call.name, input: call.arguments } })
      }
    }
    if (blocks.length === 0) blocks.push({ text: '' })
    messages.push({ role, content: blocks })
  }

  const inferenceConfig: Wire = {
    maxTokens: request.maxTokens,
    temperature: request.temperature,
  }
  const topP = request.options['top_p'] ?? request.options['topP']
  if (topP !== undefined) inferenceConfig['topP'] = Number(topP)
  const stopSequences = request.options['stop_sequences'] ?? request.options['stopSequences']
  if (stopSequences !== undefined) inferenceConfig['stopSequences'] = stopSequences
  const payload: Wire = { messages, inferenceConfig }
  if (system.length > 0) payload['system'] = system

  const specs = toolSpecs(request.tools)
  const choice = activeToolChoice(request.tools, request.toolChoice)
  if (specs.length > 0 && choice?.mode !== 'none') {
    const tools = specs.map((spec) => {
      const toolSpec: Wire = {
        name: spec.name,
        inputSchema: { json: spec.inputSchema ?? { type: 'object', properties: {} } },
      }
      if (spec.description) toolSpec['description'] = spec.description
      return { toolSpec }
    })
    const toolConfig: Wire = { tools }
    if (choice?.mode === 'auto') toolConfig['toolChoice'] = { auto: {} }
    if (choice?.mode === 'required') toolConfig['toolChoice'] = { any: {} }
    if (choice?.mode === 'tool') toolConfig['toolChoice'] = { tool: { name: choice.name } }
    payload['toolConfig'] = toolConfig
  }
  return payload
}

export function fromProviderResponse(data: Wire): ProviderCompletion {
  const output = data['output']
  const message = isRecord(output) ? output['message'] : undefined
  if (!isRecord(message) || !Array.isArray(message['content'])) {
    throw new ProviderUnavailableError('Bedrock Converse response is missing output.message.content')
  }
  const content: string[] = []
  const toolCalls: ToolCall[] = []
  for (const [index, rawBlock] of message['content'].entries()) {
    if (!isRecord(rawBlock)) continue
    if (typeof rawBlock['text'] === 'string') content.push(rawBlock['text'])
    const toolUse = rawBlock['toolUse']
    if (isRecord(toolUse)) {
      const name = toolUse['name']
      if (typeof name !== 'string' || name.length === 0) {
        throw new ProviderUnavailableError('Bedrock returned a tool call without a name')
      }
      const id = toolUse['toolUseId'] ?? `call_${index}_${name}`
      toolCalls.push(new ToolCall({ id: String(id), name, arguments: parseArguments(toolUse['input'], name) }))
    }
  }

  const usage = data['usage']
  const hasUsage = isRecord(usage) && Number.isInteger(usage['inputTokens']) && Number.isInteger(usage['outputTokens'])
  const tokenUsage = hasUsage
    ? new TokenUsage(Number(usage['inputTokens']), Number(usage['outputTokens']))
    : new TokenUsage()
  const nativeReason = typeof data['stopReason'] === 'string' ? data['stopReason'] : null
  const mapping: Record<string, FinishReason> = {
    end_turn: FinishReason.STOP,
    stop_sequence: FinishReason.STOP,
    tool_use: FinishReason.TOOL_CALLS,
    max_tokens: FinishReason.LENGTH,
    guardrail_intervened: FinishReason.CONTENT_FILTER,
    content_filtered: FinishReason.CONTENT_FILTER,
  }
  let finishReason = nativeReason === null ? null : mapping[nativeReason] ?? FinishReason.OTHER
  if (toolCalls.length > 0 && (finishReason === null || finishReason === FinishReason.STOP)) {
    finishReason = FinishReason.TOOL_CALLS
  }
  return new ProviderCompletion({
    content: content.join(''),
    toolCalls,
    finishReason,
    usage: tokenUsage,
    providerRequestId: typeof data['__gavioProviderRequestId'] === 'string'
      ? data['__gavioProviderRequestId'] as string : null,
    providerStatusCode: Number.isInteger(data['__gavioProviderStatusCode'])
      ? Number(data['__gavioProviderStatusCode']) : null,
    usageBasis: hasUsage ? 'provider-reported' : 'unknown',
  })
}

function profileId(model: string): string | null {
  for (const marker of [':inference-profile/', ':application-inference-profile/']) {
    const index = model.indexOf(marker)
    if (index >= 0) return model.slice(index + marker.length)
  }
  return /^(us|eu|apac|ca|sa|me|af|global)\./.test(model) ? model : null
}

function modelArnRegion(model: string): string | null {
  if (!model.startsWith('arn:')) return null
  const parts = model.split(':', 6)
  return parts.length === 6 && parts[3] ? parts[3] : null
}

function regionJurisdiction(region: string): string {
  return REGION_PREFIXES[region.split('-', 1)[0]!.toLowerCase()] ?? 'unknown'
}

function isRecord(value: unknown): value is Wire {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

export function bedrockAdapter(options: BedrockAdapterOptions = {}): BedrockAdapter {
  return new BedrockAdapter(options)
}
