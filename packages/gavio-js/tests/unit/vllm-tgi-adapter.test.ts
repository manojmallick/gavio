import { readFileSync } from 'node:fs'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ConfigurationError, MalformedToolCallError, ProviderCancelledError, ProviderUnavailableError, RateLimitError, ServerError } from '../../src/errors.js'
import { GavioRequest } from '../../src/request.js'
import { Provider } from '../../src/types.js'
import { buildAdapter, tgiAdapter, tgiFromProviderResponse, tgiToProviderPayload, vllmAdapter, vllmFromProviderResponse, vllmToProviderPayload } from '../../src/providers/index.js'

const vectors = JSON.parse(readFileSync(
  new URL('../../../../test-vectors/provider-adapters/v4.1-fadp07-self-hosted.json', import.meta.url),
  'utf8',
)) as Record<string, any>
const token = 'fixture-self-hosted-secret'

function request(vector = vectors.request, provider: string = Provider.VLLM, extra: Record<string, unknown> = {}): GavioRequest {
  return new GavioRequest({
    messages: vector.messages,
    model: vector.model,
    provider,
    options: vector.options,
    tools: vector.tools,
    toolChoice: vector.toolChoice,
    ...extra,
  })
}

function streamResponse(events: Record<string, unknown>[]): Response {
  const encoder = new TextEncoder()
  const frames = events.map((event) => `data: ${JSON.stringify(event)}\n\n`).join('') + 'data: [DONE]\n\n'
  const split = Math.max(1, Math.floor(frames.length / 3))
  let offset = 0
  return new Response(new ReadableStream<Uint8Array>({
    pull(controller) {
      if (offset >= frames.length) { controller.close(); return }
      controller.enqueue(encoder.encode(frames.slice(offset, offset + split)))
      offset += split
    },
  }), { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
}

function fixtureAdapter(engine: 'vllm' | 'tgi', options: Record<string, unknown> = {}) {
  const factory = engine === 'vllm' ? vllmAdapter : tgiAdapter
  return factory({ apiKey: token, baseUrl: 'http://fixture.invalid/v1', ...options } as any)
}

afterEach(() => vi.unstubAllGlobals())

describe.each([
  ['vllm', Provider.VLLM, vllmToProviderPayload, vllmFromProviderResponse],
  ['tgi', Provider.TGI, tgiToProviderPayload, tgiFromProviderResponse],
] as const)('%s self-hosted adapter', (engine, provider, toPayload, fromResponse) => {
  it('implements the shared completion, tool, and finish-reason vectors', () => {
    expect(toPayload(request(vectors.request, provider))).toEqual(vectors.expectedRequest)
    expect(toPayload(request(vectors.toolRequest, provider))).toEqual(vectors.expectedToolRequest)
    const response = fromResponse(vectors.successResponse)
    expect(response.content).toBe(vectors.expectedResponse.content)
    expect(response.finishReason).toBe(vectors.expectedResponse.finishReason)
    expect(response.usage.promptTokens).toBe(vectors.expectedResponse.promptTokens)
    expect(response.usage.completionTokens).toBe(vectors.expectedResponse.completionTokens)
    expect(response.modelVersion).toBe(vectors.expectedResponse.modelVersion)
    const tool = fromResponse(vectors.toolResponse)
    expect(tool.toolCalls.map((call) => ({ id: call.id, name: call.name, arguments: call.arguments })))
      .toEqual(vectors.expectedToolResponse.toolCalls)
    for (const testCase of vectors.finishReasonCases) {
      expect(fromResponse({ ...vectors.successResponse,
        choices: [{ ...vectors.successResponse.choices[0], finish_reason: testCase.native }],
      }).finishReason).toBe(testCase.expected)
    }
    expect(() => fromResponse({ choices: [{ message: { tool_calls: [{ function: { arguments: '{}' } }] } }] }))
      .toThrow(MalformedToolCallError)
  })

  it('uses configured bearer auth, accepts no key, and marks missing usage unknown', async () => {
    const fetch = vi.fn(async (_input: string | URL | Request, _init?: RequestInit) => new Response(JSON.stringify(vectors.successResponse), {
      status: 200, headers: { 'x-request-id': 'self-hosted-fixture-request' },
    }))
    vi.stubGlobal('fetch', fetch as unknown as typeof globalThis.fetch)
    const reported = await fixtureAdapter(engine).complete(request(vectors.request, provider))
    expect(fetch.mock.calls[0]?.[0]).toBe('http://fixture.invalid/v1/chat/completions')
    expect(fetch.mock.calls[0]?.[1]?.headers).toMatchObject({ Authorization: `Bearer ${token}` })
    expect(reported.metadata).toMatchObject({
      usageBasis: 'provider-reported',
      providerRequestId: 'self-hosted-fixture-request',
      providerStatusCode: 200,
    })
    vi.stubGlobal('fetch', vi.fn(async (_input: string | URL | Request, init?: RequestInit) => {
      expect((init?.headers as Record<string, string>)?.Authorization).toBeUndefined()
      return new Response(JSON.stringify(vectors.missingUsageResponse), { status: 200 })
    }) as unknown as typeof globalThis.fetch)
    const missing = await fixtureAdapter(engine, { apiKey: '' }).complete(request(vectors.request, provider))
    expect(missing.metadata['usageBasis']).toBe('unknown')
    expect(missing.metadata['gavioCostAssessment']).toMatchObject({ status: 'unknown', reason: 'provider-usage-unavailable' })
  })

  it('streams text and rejects stream tools before dispatch', async () => {
    const fetch = vi.fn(async (_input: string | URL | Request, _init?: RequestInit) => streamResponse(vectors.streamEvents))
    vi.stubGlobal('fetch', fetch as unknown as typeof globalThis.fetch)
    const adapter = fixtureAdapter(engine)
    const content: string[] = []
    for await (const chunk of adapter.stream!(request(vectors.request, provider))) content.push(chunk)
    expect(content.join('')).toBe(vectors.expectedStream.content)
    expect(adapter.buildStreamResponse!(request(vectors.request, provider), content.join(''), performance.now()).metadata['usageBasis'])
      .toBe(vectors.expectedStream.usageBasis)
    const count = fetch.mock.calls.length
    await expect(async () => {
      for await (const _chunk of adapter.stream!(request(vectors.toolRequest, provider))) { /* no dispatch */ }
    }).rejects.toBeInstanceOf(ConfigurationError)
    expect(fetch).toHaveBeenCalledTimes(count)
  })

  it('checks /health, maps errors, times out, and cancels before dispatch', async () => {
    let url = ''
    const healthy = vi.fn(async (input: string | URL | Request) => {
      url = String(input)
      return new Response('', { status: 200 })
    })
    vi.stubGlobal('fetch', healthy as unknown as typeof globalThis.fetch)
    expect(await fixtureAdapter(engine).healthCheck()).toBe(true)
    expect(url).toBe('http://fixture.invalid/health')
    vi.stubGlobal('fetch', vi.fn(async () => new Response('', { status: 503 })) as unknown as typeof globalThis.fetch)
    expect(await fixtureAdapter(engine).healthCheck()).toBe(false)

    for (const [status, error] of [[401, ProviderUnavailableError], [429, RateLimitError], [500, ServerError]] as const) {
      vi.stubGlobal('fetch', vi.fn(async () => new Response('{"error":"fixture"}', { status })) as unknown as typeof globalThis.fetch)
      await expect(fixtureAdapter(engine).complete(request(vectors.request, provider))).rejects.toBeInstanceOf(error)
    }
    const slowFetch = vi.fn(async (_input: string | URL | Request, init?: RequestInit) => await new Promise<Response>((_resolve, reject) => {
      init?.signal?.addEventListener('abort', () => reject(new Error('aborted')), { once: true })
    }))
    vi.stubGlobal('fetch', slowFetch as unknown as typeof globalThis.fetch)
    await expect(fixtureAdapter(engine, { timeoutMs: 5 }).complete(request(vectors.request, provider))).rejects.toThrow('timed out')
    const cancelledFetch = vi.fn(async () => new Response('{}'))
    vi.stubGlobal('fetch', cancelledFetch as unknown as typeof globalThis.fetch)
    const controller = new AbortController()
    controller.abort()
    await expect(fixtureAdapter(engine).complete(request(vectors.request, provider, { signal: controller.signal })))
      .rejects.toBeInstanceOf(ProviderCancelledError)
    expect(cancelledFetch).not.toHaveBeenCalled()
  })

  it('only declares explicitly supplied regions and registers both runtime identities', () => {
    expect(fixtureAdapter(engine, { apiKey: '' }).endpointRegions).toEqual([])
    expect(fixtureAdapter(engine, { apiKey: '', endpointRegions: vectors.endpointCases[1].declaredRegions }).endpointRegions)
      .toEqual(vectors.endpointCases[1].declaredRegions)
    expect(buildAdapter(provider).providerName).toBe(provider)
    expect(() => fixtureAdapter(engine, { baseUrl: ' ' })).toThrow(ConfigurationError)
    expect(() => fixtureAdapter(engine, { timeoutMs: 0 })).toThrow(ConfigurationError)
  })
})
