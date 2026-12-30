/** Vercel AI SDK language-model middleware backed by a Gavio Gateway. */

import type {
  LanguageModelV4,
  LanguageModelV4CallOptions,
  LanguageModelV4FinishReason,
  LanguageModelV4GenerateResult,
  LanguageModelV4Middleware,
  LanguageModelV4Prompt,
  LanguageModelV4StreamPart,
  LanguageModelV4StreamResult,
  LanguageModelV4ToolResultOutput,
  LanguageModelV4Usage,
} from '@ai-sdk/provider'

import type { Gateway, CompleteOptions } from '../gateway.js'
import type { GavioResponse } from '../response.js'
import type { Message, ToolChoice, ToolDefinition } from '../types.js'

export interface GavioVercelAiSdkMiddlewareOptions {
  /** Gateway configured with the provider adapter and Gavio policies to enforce. */
  gateway: Gateway
  agentId?: string | null
  parentTraceId?: string | null
  sessionId?: string | null
  residency?: CompleteOptions['residency']
  metadata?: Record<string, unknown>
}

/**
 * Route Vercel AI SDK generate and stream calls through Gavio.
 *
 * The wrapped model supplies the requested model ID. Its provider call methods
 * are bypassed, so credentials, routing, and provider selection come from the
 * configured Gavio Gateway. Streaming is buffered until Gavio post-interceptors
 * complete, then returned as a Vercel AI SDK stream.
 *
 * The Vercel AI SDK middleware API is experimental. This adapter currently
 * supports text prompts and client-executed function tools. Multimodal inputs,
 * provider-executed tools, and tool-approval messages are rejected explicitly.
 */
export function createGavioVercelAiSdkMiddleware(
  options: GavioVercelAiSdkMiddlewareOptions,
): LanguageModelV4Middleware {
  const { gateway } = options
  const metadata = { framework: 'vercel-ai-sdk', integration: 'vercel-ai-sdk', ...(options.metadata ?? {}) }

  return {
    specificationVersion: 'v4',
    overrideProvider: () => gateway.providerName,
    overrideModelId: ({ model }) => model.modelId,
    wrapGenerate: async ({ params, model }) => {
      const response = await gateway.complete(toCompleteOptions(params, model, options, metadata))
      return toGenerateResult(response)
    },
    wrapStream: async ({ params, model }) => {
      const response = await gateway.complete(toCompleteOptions(params, model, options, metadata))
      return toStreamResult(response)
    },
  }
}

function toCompleteOptions(
  params: LanguageModelV4CallOptions,
  model: LanguageModelV4,
  options: GavioVercelAiSdkMiddlewareOptions,
  metadata: Record<string, unknown>,
): CompleteOptions {
  const providerOptions = params.providerOptions?.[options.gateway.providerName]
  const modelOptions: Record<string, unknown> = {
    ...(isRecord(providerOptions) ? providerOptions : {}),
  }
  if (params.maxOutputTokens !== undefined) modelOptions['maxTokens'] = params.maxOutputTokens
  if (params.temperature !== undefined) modelOptions['temperature'] = params.temperature
  if (params.stopSequences !== undefined) modelOptions['stop'] = params.stopSequences
  if (params.topP !== undefined) modelOptions['topP'] = params.topP
  if (params.topK !== undefined) modelOptions['topK'] = params.topK
  if (params.presencePenalty !== undefined) modelOptions['presencePenalty'] = params.presencePenalty
  if (params.frequencyPenalty !== undefined) modelOptions['frequencyPenalty'] = params.frequencyPenalty
  if (params.seed !== undefined) modelOptions['seed'] = params.seed
  if (params.responseFormat !== undefined) modelOptions['responseFormat'] = params.responseFormat

  return {
    messages: toGavioMessages(params.prompt),
    model: model.modelId,
    agentId: options.agentId,
    parentTraceId: options.parentTraceId,
    sessionId: options.sessionId,
    residency: options.residency,
    metadata,
    options: modelOptions,
    tools: toGavioTools(params),
    toolChoice: toGavioToolChoice(params),
    signal: params.abortSignal ?? null,
  }
}

function toGavioMessages(prompt: LanguageModelV4Prompt): Message[] {
  const messages: Message[] = []
  for (const item of prompt) {
    if (item.role === 'system') {
      messages.push({ role: 'system', content: item.content })
      continue
    }
    if (item.role === 'user') {
      messages.push({ role: 'user', content: textOnly(item.content, 'user') })
      continue
    }
    if (item.role === 'assistant') {
      const text: string[] = []
      const toolCalls: Array<{ id: string; name: string; arguments: Record<string, unknown> }> = []
      for (const part of item.content) {
        if (part.type === 'text') {
          text.push(part.text)
        } else if (part.type === 'tool-call') {
          if (part.providerExecuted) {
            throw new TypeError('Gavio Vercel AI SDK middleware does not support provider-executed tools')
          }
          toolCalls.push({
            id: part.toolCallId,
            name: part.toolName,
            arguments: asJsonObject(part.input, 'assistant tool-call input'),
          })
        } else {
          throw new TypeError(`Gavio Vercel AI SDK middleware does not support assistant ${part.type} prompt parts`)
        }
      }
      messages.push({ role: 'assistant', content: text.join(''), ...(toolCalls.length ? { toolCalls } : {}) })
      continue
    }

    const results: Message[] = []
    for (const part of item.content) {
      if (part.type !== 'tool-result') {
        throw new TypeError(`Gavio Vercel AI SDK middleware does not support tool ${part.type} prompt parts`)
      }
      const output = toToolResult(part.output)
      results.push({
        role: 'tool',
        toolCallId: part.toolCallId,
        name: part.toolName,
        content: output.content,
        isError: output.isError,
      })
    }
    messages.push(...results)
  }
  return messages
}

function toToolResult(output: LanguageModelV4ToolResultOutput): { content: string; isError: boolean } {
  if (output.type === 'text') return { content: output.value, isError: false }
  if (output.type === 'json') return { content: JSON.stringify(output.value), isError: false }
  if (output.type === 'error-text') return { content: output.value, isError: true }
  if (output.type === 'error-json') return { content: JSON.stringify(output.value), isError: true }
  if (output.type === 'execution-denied') {
    return { content: output.reason ?? 'Tool execution denied', isError: true }
  }
  throw new TypeError('Gavio Vercel AI SDK middleware does not support multimodal tool results')
}

function textOnly(parts: Array<{ type: string; text?: string }>, role: string): string {
  return parts
    .map((part) => {
      if (part.type !== 'text' || typeof part.text !== 'string') {
        throw new TypeError(`Gavio Vercel AI SDK middleware currently supports text-only ${role} messages`)
      }
      return part.text
    })
    .join('')
}

function toGavioTools(params: LanguageModelV4CallOptions): ToolDefinition[] | null {
  if (params.tools === undefined || params.tools.length === 0) return null
  return params.tools.map((tool) => {
    if (tool.type !== 'function') {
      throw new TypeError('Gavio Vercel AI SDK middleware currently supports function tools only')
    }
    return {
      name: tool.name,
      ...(tool.description ? { description: tool.description } : {}),
      inputSchema: tool.inputSchema as unknown as Record<string, unknown>,
    }
  })
}

function toGavioToolChoice(params: LanguageModelV4CallOptions): ToolChoice | null {
  if (params.toolChoice === undefined || params.toolChoice.type === 'auto') return null
  if (params.toolChoice.type === 'none') return 'none'
  if (params.toolChoice.type === 'required') return 'required'
  return { name: params.toolChoice.toolName }
}

function toGenerateResult(response: GavioResponse): LanguageModelV4GenerateResult {
  const content: LanguageModelV4GenerateResult['content'] = []
  if (response.content.length > 0) content.push({ type: 'text', text: response.content })
  for (const call of response.toolCalls) {
    content.push({
      type: 'tool-call',
      toolCallId: call.id,
      toolName: call.name,
      input: JSON.stringify(call.arguments),
    })
  }
  return {
    content,
    finishReason: toFinishReason(response),
    usage: toUsage(response),
    providerMetadata: { gavio: gavioMetadata(response) },
    response: {
      id: response.traceId,
      timestamp: new Date(),
      modelId: response.modelVersion || response.model,
    },
    warnings: [],
  }
}

function toStreamResult(response: GavioResponse): LanguageModelV4StreamResult {
  const stream = new ReadableStream<LanguageModelV4StreamPart>({
    start(controller) {
      controller.enqueue({ type: 'stream-start', warnings: [] })
      controller.enqueue({
        type: 'response-metadata',
        id: response.traceId,
        timestamp: new Date(),
        modelId: response.modelVersion || response.model,
      })
      if (response.content.length > 0) {
        controller.enqueue({ type: 'text-start', id: 'gavio-text' })
        controller.enqueue({ type: 'text-delta', id: 'gavio-text', delta: response.content })
        controller.enqueue({ type: 'text-end', id: 'gavio-text' })
      }
      for (const call of response.toolCalls) {
        controller.enqueue({
          type: 'tool-call',
          toolCallId: call.id,
          toolName: call.name,
          input: JSON.stringify(call.arguments),
        })
      }
      controller.enqueue({
        type: 'finish',
        usage: toUsage(response),
        finishReason: toFinishReason(response),
        providerMetadata: { gavio: gavioMetadata(response) },
      })
      controller.close()
    },
  })
  return { stream }
}

function toUsage(response: GavioResponse): LanguageModelV4Usage {
  return {
    inputTokens: {
      total: response.usage.promptTokens,
      noCache: undefined,
      cacheRead: undefined,
      cacheWrite: undefined,
    },
    outputTokens: {
      total: response.usage.completionTokens,
      text: undefined,
      reasoning: undefined,
    },
    raw: {
      promptTokens: response.usage.promptTokens,
      completionTokens: response.usage.completionTokens,
      totalTokens: response.usage.totalTokens,
    },
  }
}

function toFinishReason(response: GavioResponse): LanguageModelV4FinishReason {
  const raw = response.finishReason ?? (response.toolCalls.length ? 'tool_calls' : 'stop')
  const unified = raw === 'tool_calls'
    ? 'tool-calls'
    : raw === 'content_filter'
      ? 'content-filter'
      : raw === 'length' || raw === 'stop'
        ? raw
        : 'other'
  return { unified, raw }
}

function gavioMetadata(response: GavioResponse): {
  traceId: string
  provider: string
  model: string
  costUsd: number
  latencyMs: number
  cacheHit: boolean
  interceptorsFired: string[]
} {
  return {
    traceId: response.traceId,
    provider: response.provider,
    model: response.modelVersion || response.model,
    costUsd: response.costUsd,
    latencyMs: response.latencyMs,
    cacheHit: response.cacheHit,
    interceptorsFired: [...response.interceptorsFired],
  }
}

function asJsonObject(value: unknown, label: string): Record<string, unknown> {
  if (!isRecord(value)) throw new TypeError(`${label} must be a JSON object`)
  return value
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}
