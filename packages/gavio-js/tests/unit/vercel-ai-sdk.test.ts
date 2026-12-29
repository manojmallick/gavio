import { describe, expect, it } from 'vitest'

import type {
  LanguageModelV4,
  LanguageModelV4CallOptions,
  LanguageModelV4StreamPart,
} from '@ai-sdk/provider'

import { Gateway } from '../../src/gateway.js'
import { piiGuard } from '../../src/interceptors/pii/index.js'
import { GavioRequest } from '../../src/request.js'
import { GavioResponse } from '../../src/response.js'
import { PiiMode, TokenUsage } from '../../src/types.js'
import type { ProviderAdapter } from '../../src/providers/base.js'
import { createGavioVercelAiSdkMiddleware } from '../../src/frameworks/vercel-ai-sdk.js'

describe('Vercel AI SDK middleware', () => {
  it('routes generate through Gavio and returns governed trace and usage metadata', async () => {
    let providerCalls = 0
    const abortSignal = new AbortController().signal
    const adapter = providerAdapter((request) => {
      providerCalls += 1
      expect(request.metadata).toMatchObject({ framework: 'vercel-ai-sdk', integration: 'vercel-ai-sdk', tenant: 'acme' })
      expect(request.signal).toBe(abortSignal)
      expect(request.messages).toEqual([
        { role: 'system', content: 'Keep answers brief.' },
        { role: 'user', content: 'What is the status?' },
      ])
      expect(request.options).toMatchObject({ temperature: 0.2, maxTokens: 48, topP: 0.6 })
      return responseFor(request)
    })
    const gateway = new Gateway({ adapter })
    const middleware = createGavioVercelAiSdkMiddleware({ gateway, metadata: { tenant: 'acme' } })
    let wrappedProviderCalls = 0
    const result = await middleware.wrapGenerate!({
      doGenerate: async () => {
        wrappedProviderCalls += 1
        throw new Error('the wrapped provider should not be called')
      },
      doStream: async () => {
        throw new Error('the wrapped provider should not be called')
      },
      params: callOptions({ abortSignal }),
      model: languageModel(),
    })

    expect(providerCalls).toBe(1)
    expect(wrappedProviderCalls).toBe(0)
    expect(result.content).toEqual([{ type: 'text', text: 'governed answer' }])
    expect(result.usage.inputTokens.total).toBe(4)
    expect(result.usage.outputTokens.total).toBe(2)
    expect(result.providerMetadata?.gavio).toMatchObject({
      provider: 'mock',
      model: 'mock-model',
      costUsd: 0.001,
    })
  })

  it('maps tool definitions, tool history, and tool choice through Gavio', async () => {
    let captured: GavioRequest | undefined
    const adapter = providerAdapter((request) => {
      captured = request
      return responseFor(request, {
        content: '',
        toolCalls: [{ id: 'call-1', name: 'lookup', arguments: { key: 'x' } }],
        finishReason: 'tool_calls',
      })
    })
    const middleware = createGavioVercelAiSdkMiddleware({ gateway: new Gateway({ adapter }) })
    const params = callOptions({
      prompt: [
        { role: 'user', content: [{ type: 'text', text: 'Look this up.' }] },
        {
          role: 'assistant',
          content: [{ type: 'tool-call', toolCallId: 'old-call', toolName: 'lookup', input: { key: 'prior' } }],
        },
        {
          role: 'tool',
          content: [{ type: 'tool-result', toolCallId: 'old-call', toolName: 'lookup', output: { type: 'json', value: { ok: true } } }],
        },
      ],
      tools: [{
        type: 'function',
        name: 'lookup',
        description: 'Read an item',
        inputSchema: { type: 'object', properties: { key: { type: 'string' } } },
      }],
      toolChoice: { type: 'tool', toolName: 'lookup' },
    })
    const result = await middleware.wrapGenerate!({
      doGenerate: async () => {
        throw new Error('the wrapped provider should not be called')
      },
      doStream: async () => {
        throw new Error('the wrapped provider should not be called')
      },
      params,
      model: languageModel(),
    })

    expect(captured?.messages[1]).toMatchObject({
      role: 'assistant',
      toolCalls: [{ id: 'old-call', name: 'lookup', arguments: { key: 'prior' } }],
    })
    expect(captured?.messages[2]).toMatchObject({
      role: 'tool',
      toolCallId: 'old-call',
      content: '{"ok":true}',
      isError: false,
    })
    expect(captured?.tools).toMatchObject([{ name: 'lookup', inputSchema: { type: 'object' } }])
    expect(captured?.toolChoice).toEqual({ name: 'lookup' })
    expect(result.content).toEqual([{
      type: 'tool-call',
      toolCallId: 'call-1',
      toolName: 'lookup',
      input: '{"key":"x"}',
    }])
    expect(result.finishReason.unified).toBe('tool-calls')
  })

  it('runs PII blocking before dispatching to the provider', async () => {
    let providerCalls = 0
    const gateway = new Gateway({ adapter: providerAdapter((request) => {
      providerCalls += 1
      return responseFor(request)
    }) }).use(piiGuard({ mode: PiiMode.BLOCK }))
    const middleware = createGavioVercelAiSdkMiddleware({ gateway })

    await expect(middleware.wrapGenerate!({
      doGenerate: async () => {
        throw new Error('the wrapped provider should not be called')
      },
      doStream: async () => {
        throw new Error('the wrapped provider should not be called')
      },
      params: callOptions({
        prompt: [{ role: 'user', content: [{ type: 'text', text: 'Contact jane@example.com.' }] }],
      }),
      model: languageModel(),
    })).rejects.toThrow(/blocked/i)

    expect(providerCalls).toBe(0)
  })

  it('returns a buffered Vercel stream after the Gavio pipeline completes', async () => {
    const middleware = createGavioVercelAiSdkMiddleware({
      gateway: new Gateway({ adapter: providerAdapter((request) => responseFor(request)) }),
    })
    const result = await middleware.wrapStream!({
      doGenerate: async () => {
        throw new Error('the wrapped provider should not be called')
      },
      doStream: async () => {
        throw new Error('the wrapped provider should not be called')
      },
      params: callOptions(),
      model: languageModel(),
    })
    const reader = result.stream.getReader()
    const parts: LanguageModelV4StreamPart[] = []
    while (true) {
      const next = await reader.read()
      if (next.done) break
      parts.push(next.value)
    }

    expect(parts.map((part) => part.type)).toEqual([
      'stream-start', 'response-metadata', 'text-start', 'text-delta', 'text-end', 'finish',
    ])
    expect(parts.find((part) => part.type === 'text-delta')).toMatchObject({ delta: 'governed answer' })
    expect(parts.find((part) => part.type === 'finish')).toMatchObject({
      providerMetadata: { gavio: { provider: 'mock', model: 'mock-model' } },
    })
  })

  it('rejects multimodal prompt parts explicitly', async () => {
    const middleware = createGavioVercelAiSdkMiddleware({
      gateway: new Gateway({ adapter: providerAdapter((request) => responseFor(request)) }),
    })
    await expect(middleware.wrapGenerate!({
      doGenerate: async () => {
        throw new Error('the wrapped provider should not be called')
      },
      doStream: async () => {
        throw new Error('the wrapped provider should not be called')
      },
      params: callOptions({
        prompt: [{ role: 'user', content: [{ type: 'file', mediaType: 'image/png', data: { type: 'data', data: 'AA==' } }] }],
      }),
      model: languageModel(),
    })).rejects.toThrow(/text-only user messages/)
  })
})

function callOptions(overrides: Partial<LanguageModelV4CallOptions> = {}): LanguageModelV4CallOptions {
  return {
    prompt: [
      { role: 'system', content: 'Keep answers brief.' },
      { role: 'user', content: [{ type: 'text', text: 'What is the status?' }] },
    ],
    temperature: 0.2,
    maxOutputTokens: 48,
    providerOptions: { mock: { topP: 0.6 } },
    ...overrides,
  }
}

function languageModel(): LanguageModelV4 {
  return {
    specificationVersion: 'v4',
    provider: 'mock.chat',
    modelId: 'mock-model',
    supportedUrls: {},
    doGenerate: async () => {
      throw new Error('unexpected model call')
    },
    doStream: async () => {
      throw new Error('unexpected model call')
    },
  }
}

function providerAdapter(
  complete: (request: GavioRequest) => GavioResponse,
): ProviderAdapter {
  return {
    providerName: 'mock',
    complete: async (request) => complete(request),
    healthCheck: async () => true,
  }
}

function responseFor(
  request: GavioRequest,
  changes: Partial<ConstructorParameters<typeof GavioResponse>[0]> = {},
): GavioResponse {
  return new GavioResponse({
    traceId: request.traceId,
    content: 'governed answer',
    model: request.model,
    modelVersion: 'mock-model',
    provider: 'mock',
    usage: new TokenUsage(4, 2),
    costUsd: 0.001,
    latencyMs: 8,
    interceptorsFired: ['test-policy'],
    ...changes,
  })
}
