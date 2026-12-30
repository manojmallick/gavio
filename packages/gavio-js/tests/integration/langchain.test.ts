import { describe, expect, it } from 'vitest'
import { AIMessage, ChatMessage, HumanMessage, ToolMessage } from '@langchain/core/messages'

import { auditInterceptor } from '../../src/interceptors/audit/index.js'
import { Gateway } from '../../src/gateway.js'
import { GavioResponse } from '../../src/response.js'
import { BaseProviderAdapter } from '../../src/providers/base.js'
import type { GavioRequest } from '../../src/request.js'
import { FinishReason, TokenUsage } from '../../src/types.js'
import { GavioChatModel } from '../../src/frameworks/langchain.js'

class RecordingAdapter extends BaseProviderAdapter {
  readonly requests: GavioRequest[] = []

  get providerName(): string {
    return 'mock'
  }

  async complete(request: GavioRequest): Promise<GavioResponse> {
    this.requests.push(request)
    return new GavioResponse({
      traceId: `trace-${this.requests.length}`,
      content: 'governed response',
      model: request.model,
      provider: this.providerName,
      usage: new TokenUsage(3, 5),
      finishReason: request.tools?.length ? FinishReason.TOOL_CALLS : FinishReason.STOP,
      toolCalls: request.tools?.length
        ? [{ id: 'call-1', name: 'lookup', arguments: { query: 'gavio' } }]
        : [],
    })
  }

  async healthCheck(): Promise<boolean> {
    return true
  }
}

function buildModel(adapter = new RecordingAdapter()): {
  adapter: RecordingAdapter
  model: GavioChatModel
} {
  const gateway = new Gateway({ adapter })
  gateway.use(auditInterceptor())
  return {
    adapter,
    model: new GavioChatModel({
      gateway,
      modelName: 'gavio-test-model',
      agentId: 'support-agent',
      metadata: { tenant: 'acme', feature: 'support' },
    }),
  }
}

describe('GavioChatModel', () => {
  it('routes LangChain messages through the Gavio Gateway and returns evidence', async () => {
    const { adapter, model } = buildModel()

    const result = await model.invoke([new HumanMessage('hello')])

    expect(result).toBeInstanceOf(AIMessage)
    expect(result.content).toBe('governed response')
    expect(result.usage_metadata).toEqual({ input_tokens: 3, output_tokens: 5, total_tokens: 8 })
    expect(result.response_metadata['gavio']).toMatchObject({ provider: 'mock', traceId: 'trace-1' })
    expect(adapter.requests).toHaveLength(1)
    expect(adapter.requests[0]?.messages).toEqual([{ role: 'user', content: 'hello' }])
    expect(adapter.requests[0]?.metadata).toMatchObject({ tenant: 'acme', feature: 'support' })
  })

  it('binds LangChain tools and maps tool-call messages', async () => {
    const { adapter, model } = buildModel()
    const tool = {
      name: 'lookup',
      description: 'Look up a Gavio fact',
      parameters: {
        type: 'object',
        properties: { query: { type: 'string' } },
        required: ['query'],
      },
    }

    const result = await model.bindTools([tool], { tool_choice: 'any' }).invoke('find it')

    expect(result).toBeInstanceOf(AIMessage)
    expect(result.tool_calls).toEqual([
      { name: 'lookup', args: { query: 'gavio' }, id: 'call-1', type: 'tool_call' },
    ])
    expect(adapter.requests[0]?.tools).toEqual([
      { name: 'lookup', description: 'Look up a Gavio fact', inputSchema: tool.parameters },
    ])
    expect(adapter.requests[0]?.toolChoice).toBe('required')
  })

  it('preserves assistant tool requests and tool results on later calls', async () => {
    const { adapter, model } = buildModel()

    await model.invoke([
      new HumanMessage('find it'),
      new AIMessage({
        content: '',
        tool_calls: [{ name: 'lookup', args: { query: 'gavio' }, id: 'call-1', type: 'tool_call' }],
      }),
      new ToolMessage({ content: 'found', tool_call_id: 'call-1', name: 'lookup' }),
    ])

    expect(adapter.requests[0]?.messages).toEqual([
      { role: 'user', content: 'find it' },
      {
        role: 'assistant',
        content: '',
        toolCalls: [{ id: 'call-1', name: 'lookup', arguments: { query: 'gavio' } }],
      },
      { role: 'tool', content: 'found', toolCallId: 'call-1', name: 'lookup' },
    ])
  })

  it('preserves generic LangChain chat message roles', async () => {
    const { adapter, model } = buildModel()

    await model.invoke([new ChatMessage('review this', 'reviewer')])

    expect(adapter.requests[0]?.messages).toEqual([{ role: 'reviewer', content: 'review this' }])
  })

  it('fails clearly for unsupported multimodal message content', async () => {
    const { model } = buildModel()
    await expect(
      model.invoke([new HumanMessage({ content: [{ type: 'text', text: 'hello' }] })]),
    ).rejects.toThrow('multimodal LangChain content blocks are not supported')
  })

  it('propagates provider failures from the Gavio Gateway', async () => {
    class FailingAdapter extends RecordingAdapter {
      override async complete(_request: GavioRequest): Promise<GavioResponse> {
        throw new Error('mock provider failed')
      }
    }

    const { model } = buildModel(new FailingAdapter())
    await expect(model.invoke('fail this request')).rejects.toThrow('mock provider failed')
  })

  it('passes an invocation AbortSignal to the Gavio Gateway', async () => {
    const { adapter, model } = buildModel()
    const signal = new AbortController().signal

    await model.invoke('abort-aware request', { signal })

    expect(adapter.requests[0]?.signal).toBe(signal)
  })

  it('propagates framework cancellation to an in-flight Gateway request', async () => {
    class AbortAwareAdapter extends RecordingAdapter {
      aborted = false

      override async complete(request: GavioRequest): Promise<GavioResponse> {
        this.requests.push(request)
        return new Promise((_resolve, reject) => {
          if (!request.signal) {
            reject(new Error('Gavio signal was not forwarded'))
            return
          }
          request.signal.addEventListener(
            'abort',
            () => {
              this.aborted = true
              reject(new Error('provider request cancelled'))
            },
            { once: true },
          )
        })
      }
    }

    const adapter = new AbortAwareAdapter()
    const { model } = buildModel(adapter)
    const controller = new AbortController()
    const pending = model.invoke('abort this request', { signal: controller.signal })
    while (adapter.requests.length === 0) await new Promise((resolve) => setTimeout(resolve, 0))
    controller.abort()

    await expect(pending).rejects.toThrow('provider request cancelled')
    expect(adapter.aborted).toBe(true)
  })
})
