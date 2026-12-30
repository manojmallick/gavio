/** LangChain chat-model bridge that routes calls through a Gavio Gateway. */

import { AIMessage, type BaseMessage } from '@langchain/core/messages'
import {
  BaseChatModel,
  type BaseChatModelCallOptions,
  type BindToolsInput,
} from '@langchain/core/language_models/chat_models'
import type { BaseLanguageModelInput } from '@langchain/core/language_models/base'
import type { AIMessageChunk } from '@langchain/core/messages'
import type { ChatResult } from '@langchain/core/outputs'
import { RunnableBinding, type Runnable } from '@langchain/core/runnables'
import { convertToOpenAITool } from '@langchain/core/utils/function_calling'

import type { Gateway } from '../gateway.js'
import type { CompleteOptions } from '../gateway.js'
import type { GavioResponse } from '../response.js'
import type { Message, ToolChoice, ToolDefinition } from '../types.js'

export interface GavioChatModelOptions {
  gateway: Gateway
  modelName?: string
  agentId?: string | null
  parentTraceId?: string | null
  sessionId?: string | null
  residency?: CompleteOptions['residency']
  metadata?: Record<string, unknown>
  modelOptions?: Record<string, unknown>
}

export interface GavioChatModelCallOptions extends BaseChatModelCallOptions {
  tools?: ToolDefinition[]
  toolChoice?: ToolChoice | null
}

/**
 * Use a Gavio Gateway as a LangChain chat model.
 *
 * Configure the Gateway with the desired provider adapter and interceptors.
 * LangChain and LangGraph model calls then use that Gateway execution path.
 * Gavio currently buffers streamed provider output until post-interceptors have
 * completed, so this adapter does not promise token-time streaming.
 */
export class GavioChatModel extends BaseChatModel<GavioChatModelCallOptions> {
  private readonly gateway: Gateway
  private readonly modelName?: string
  private readonly agentId?: string | null
  private readonly parentTraceId?: string | null
  private readonly sessionId?: string | null
  private readonly residency?: CompleteOptions['residency']
  private readonly gavioMetadata: Record<string, unknown>
  private readonly modelOptions: Record<string, unknown>

  constructor(options: GavioChatModelOptions) {
    super({})
    this.gateway = options.gateway
    this.modelName = options.modelName
    this.agentId = options.agentId
    this.parentTraceId = options.parentTraceId
    this.sessionId = options.sessionId
    this.residency = options.residency
    this.gavioMetadata = { ...(options.metadata ?? {}) }
    this.modelOptions = { ...(options.modelOptions ?? {}) }
  }

  _llmType(): string {
    return 'gavio'
  }

  override bindTools(
    tools: BindToolsInput[],
    kwargs?: Partial<GavioChatModelCallOptions>,
  ): Runnable<BaseLanguageModelInput, AIMessageChunk, GavioChatModelCallOptions> {
    const normalized = tools.map(toGavioTool)
    const toolChoice = normalizeToolChoice(kwargs?.tool_choice ?? kwargs?.toolChoice)
    return new RunnableBinding({
      bound: this,
      config: {},
      kwargs: { ...kwargs, tools: normalized, toolChoice },
    }) as Runnable<BaseLanguageModelInput, AIMessageChunk, GavioChatModelCallOptions>
  }

  async _generate(
    messages: BaseMessage[],
    options: GavioChatModelCallOptions,
  ): Promise<ChatResult> {
    const tools = options.tools
    const toolChoice = options.toolChoice ?? options.tool_choice
    const stop = options.stop
    const signal = (options as GavioChatModelCallOptions & { signal?: AbortSignal }).signal
    const providerOptions: Record<string, unknown> = { ...options }
    delete providerOptions.tools
    delete providerOptions.toolChoice
    delete providerOptions.tool_choice
    delete providerOptions.stop
    delete providerOptions.signal
    delete providerOptions.maxRetries
    const response = await this.gateway.complete({
      messages: toGavioMessages(messages),
      model: this.modelName,
      agentId: this.agentId,
      parentTraceId: this.parentTraceId,
      sessionId: this.sessionId,
      residency: this.residency,
      metadata: this.gavioMetadata,
      tools: tools ?? null,
      toolChoice: normalizeToolChoice(toolChoice),
      options: { ...this.modelOptions, ...providerOptions, ...(stop ? { stop } : {}) },
      signal: signal ?? null,
    })
    return toChatResult(response)
  }
}

function toGavioMessages(messages: BaseMessage[]): Message[] {
  return messages.map((message) => {
    if (typeof message.content !== 'string') {
      throw new TypeError(
        'GavioChatModel currently supports text message content only; multimodal LangChain content blocks are not supported',
      )
    }
    const type = message.getType()
    const role =
      type === 'human'
        ? 'user'
        : type === 'ai'
          ? 'assistant'
          : type === 'generic' && 'role' in message && typeof message.role === 'string'
            ? message.role
            : type
    const converted: Message = { role, content: message.content }
    if (message.name) converted.name = message.name
    if ('tool_call_id' in message && typeof message.tool_call_id === 'string') {
      converted.toolCallId = message.tool_call_id
    }
    if (type === 'ai' && 'tool_calls' in message && Array.isArray(message.tool_calls)) {
      converted.toolCalls = message.tool_calls.map((call, index) => ({
        id: call.id ?? `call_${index}`,
        name: call.name,
        arguments: call.args ?? {},
      }))
    }
    return converted
  })
}

function toGavioTool(tool: BindToolsInput): ToolDefinition {
  const definition = convertToOpenAITool(tool)
  const callable = 'function' in definition ? definition.function : definition
  if (!callable.name) throw new Error('LangChain tool must have a function name')
  const schema = callable.parameters ?? { type: 'object', properties: {} }
  if (typeof schema !== 'object' || schema === null || Array.isArray(schema)) {
    throw new TypeError('LangChain tool parameters must be a JSON schema object')
  }
  return {
    name: callable.name,
    ...(callable.description ? { description: callable.description } : {}),
    inputSchema: schema as Record<string, unknown>,
  }
}

function normalizeToolChoice(
  choice: GavioChatModelCallOptions['tool_choice'] | GavioChatModelCallOptions['toolChoice'],
): ToolChoice | null {
  if (choice == null || choice === 'auto' || choice === 'none' || choice === 'required') return choice ?? null
  if (choice === 'any') return 'required'
  if (typeof choice === 'string') return { name: choice }
  if (typeof choice === 'object') {
    const functionName = 'function' in choice ? choice.function?.name : undefined
    const name = functionName ?? ('name' in choice ? choice.name : undefined)
    if (typeof name === 'string' && name.length > 0) return { name }
  }
  throw new TypeError(`Unsupported LangChain tool choice: ${String(choice)}`)
}

function toChatResult(response: GavioResponse): ChatResult {
  const usage = {
    input_tokens: response.usage.promptTokens,
    output_tokens: response.usage.completionTokens,
    total_tokens: response.usage.totalTokens,
  }
  const gavio = {
    traceId: response.traceId,
    provider: response.provider,
    model: response.modelVersion || response.model,
    costUsd: response.costUsd,
    latencyMs: response.latencyMs,
    cacheHit: response.cacheHit,
    interceptorsFired: [...response.interceptorsFired],
  }
  const finishReason = response.finishReason ?? undefined
  const message = new AIMessage({
    content: response.content,
    tool_calls: response.toolCalls.map((call) => ({
      id: call.id,
      name: call.name,
      args: call.arguments,
      type: 'tool_call',
    })),
    usage_metadata: usage,
    response_metadata: { gavio, finish_reason: finishReason },
  })
  return {
    generations: [
      {
        text: response.content,
        message,
        generationInfo: { finish_reason: finishReason, gavio },
      },
    ],
    llmOutput: { tokenUsage: usage, modelName: gavio.model, gavio },
  }
}
