import { readFileSync } from 'node:fs'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Gateway } from '../../src/gateway.js'
import { ConfigurationError, MalformedToolCallError, ProviderCancelledError, RateLimitError, ResidencyPolicyBlockedError } from '../../src/errors.js'
import { GavioRequest } from '../../src/request.js'
import { Provider } from '../../src/types.js'
import { buildAdapter, mistralAdapter, mistralFromProviderResponse, mistralToProviderPayload } from '../../src/providers/index.js'

const vectors = JSON.parse(readFileSync(
  new URL('../../../../test-vectors/provider-adapters/v4.1-fadp06-mistral.json', import.meta.url),
  'utf8',
)) as Record<string, any>
const token = 'fixture-mistral-secret'

function request(vector = vectors.request, extra: Record<string, unknown> = {}): GavioRequest {
  return new GavioRequest({
    messages: vector.messages,
    model: vector.model,
    provider: Provider.MISTRAL,
    options: vector.options,
    tools: vector.tools,
    toolChoice: vector.toolChoice,
    ...extra,
  })
}

function fixtureAdapter(options: Record<string, unknown> = {}) {
  return mistralAdapter({ apiKey: token, baseUrl: 'http://fixture.invalid/v1', ...options } as any)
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

afterEach(() => vi.unstubAllGlobals())

describe('Mistral La Plateforme adapter', () => {
  it('builds the native request and normalizes completion, tool, and finish-reason vectors', () => {
    expect(mistralToProviderPayload(request())).toEqual(vectors.expectedRequest)
    expect(mistralToProviderPayload(request(vectors.toolRequest))).toEqual(vectors.expectedToolRequest)
    const response = mistralFromProviderResponse(vectors.successResponse)
    expect(response.content).toBe(vectors.expectedResponse.content)
    expect(response.finishReason).toBe(vectors.expectedResponse.finishReason)
    expect(response.usage.promptTokens).toBe(vectors.expectedResponse.promptTokens)
    expect(response.usage.completionTokens).toBe(vectors.expectedResponse.completionTokens)
    expect(response.modelVersion).toBe(vectors.expectedResponse.modelVersion)
    const tool = mistralFromProviderResponse(vectors.toolResponse)
    expect(tool.content).toBe(vectors.expectedToolResponse.content)
    expect(tool.toolCalls.map((call) => ({ id: call.id, name: call.name, arguments: call.arguments })))
      .toEqual(vectors.expectedToolResponse.toolCalls)
    for (const testCase of vectors.finishReasonCases) {
      expect(mistralFromProviderResponse({ ...vectors.successResponse,
        choices: [{ ...vectors.successResponse.choices[0], finish_reason: testCase.native }],
      }).finishReason).toBe(testCase.expected)
    }
    expect(() => mistralFromProviderResponse({ choices: [{ message: { tool_calls: [{ function: { arguments: '{}' } }] } }] }))
      .toThrow(MalformedToolCallError)
  })

  it('reports provider usage when present and unknown when absent', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(vectors.successResponse), { status: 200 })))
    const reported = await fixtureAdapter().complete(request())
    expect(reported.metadata['usageBasis']).toBe('provider-reported')
    expect(reported.usage.promptTokens).toBe(11)
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(vectors.missingUsageResponse), { status: 200 })))
    const missing = await fixtureAdapter().complete(request())
    expect(missing.metadata['usageBasis']).toBe('unknown')
    expect(missing.metadata['gavioCostAssessment']).toMatchObject({ status: 'unknown', reason: 'provider-usage-unavailable' })
  })

  it('posts to the native endpoint with bearer authentication and keeps provider request metadata', async () => {
    const fetch = vi.fn(async (_input: string | URL | Request, _init?: RequestInit) => new Response(JSON.stringify(vectors.successResponse), {
      status: 200, headers: { 'x-request-id': 'mistral-fixture-request' },
    }))
    vi.stubGlobal('fetch', fetch as unknown as typeof globalThis.fetch)
    const result = await fixtureAdapter().complete(request())
    expect(fetch).toHaveBeenCalledOnce()
    const [url, init] = fetch.mock.calls[0]!
    expect(String(url)).toBe('http://fixture.invalid/v1/chat/completions')
    expect((init as RequestInit).headers).toMatchObject({ Authorization: `Bearer ${token}` })
    expect(result.metadata['providerRequestId']).toBe('mistral-fixture-request')
    expect(result.metadata['providerStatusCode']).toBe(200)
  })

  it('streams text through SSE and marks response usage as estimated', async () => {
    const fetch = vi.fn(async (_input: string | URL | Request, _init?: RequestInit) => streamResponse(vectors.streamEvents))
    vi.stubGlobal('fetch', fetch as unknown as typeof globalThis.fetch)
    const adapter = fixtureAdapter()
    const gateway = new Gateway({ adapter, model: vectors.request.model })
    const output: string[] = []
    for await (const chunk of gateway.stream({ messages: vectors.request.messages, model: vectors.request.model })) output.push(chunk)
    expect(output.join('')).toBe(vectors.expectedStream.content)
    expect(fetch.mock.calls[0]?.[0]).toBe('http://fixture.invalid/v1/chat/completions')
    expect(JSON.parse(String(fetch.mock.calls[0]?.[1]?.body))).toMatchObject({ stream: true })
    expect(adapter.buildStreamResponse(request(), vectors.expectedStream.content, performance.now()).metadata['usageBasis'])
      .toBe(vectors.expectedStream.usageBasis)
  })

  it('rejects streamed tools before dispatch', async () => {
    const fetch = vi.fn(async (_input?: string | URL | Request, _init?: RequestInit) => new Response('{}'))
    vi.stubGlobal('fetch', fetch as unknown as typeof globalThis.fetch)
    const adapter = fixtureAdapter()
    await expect(async () => {
      for await (const _chunk of adapter.stream(request(vectors.toolRequest))) { /* no dispatch expected */ }
    }).rejects.toBeInstanceOf(ConfigurationError)
    expect(fetch).not.toHaveBeenCalled()
  })

  it('declares only official EU and US endpoint regions and fails closed for unknown endpoints', async () => {
    expect(() => mistralAdapter({ apiKey: token, baseUrl: '   ' })).toThrow(ConfigurationError)
    expect(mistralAdapter({ apiKey: token }).endpointRegions).toEqual([])
    expect(mistralAdapter({ apiKey: token, region: 'eu' }).endpointRegions).toEqual(vectors.endpointCases[1]?.declaredRegions)
    expect(mistralAdapter({ apiKey: token, region: 'us' }).endpointRegions).toEqual(vectors.endpointCases[2]?.declaredRegions)
    expect(mistralAdapter({ apiKey: token, region: 'eu', baseUrl: 'http://127.0.0.1:8080/v1' }).endpointRegions).toEqual([])
    expect(() => mistralAdapter({ apiKey: token, region: 'eu', baseUrl: 'https://api.us.mistral.ai/v1' }))
      .toThrow(ConfigurationError)
    const fetch = vi.fn(async (_input?: string | URL | Request, _init?: RequestInit) => new Response('{}'))
    vi.stubGlobal('fetch', fetch as unknown as typeof globalThis.fetch)
    const gateway = new Gateway({ adapter: mistralAdapter({ apiKey: token }), model: vectors.request.model })
    await expect(gateway.complete({ messages: vectors.request.messages, model: vectors.request.model, residency: 'eu' }))
      .rejects.toBeInstanceOf(ResidencyPolicyBlockedError)
    expect(fetch).not.toHaveBeenCalled()
  })

  it('registers as the default Mistral provider and maps HTTP rate limits', async () => {
    expect(buildAdapter(Provider.MISTRAL).providerName).toBe(Provider.MISTRAL)
    vi.stubGlobal('fetch', vi.fn(async (_input: string | URL | Request, _init?: RequestInit) => new Response('{"error":"limited"}', { status: 429 })))
    await expect(fixtureAdapter().complete(request())).rejects.toBeInstanceOf(RateLimitError)
  })

  it('cancels before dispatch without claiming a provider call', async () => {
    const fetch = vi.fn(async (_input: string | URL | Request, _init?: RequestInit) => new Response('{}'))
    vi.stubGlobal('fetch', fetch as unknown as typeof globalThis.fetch)
    const controller = new AbortController()
    controller.abort()
    await expect(fixtureAdapter().complete(request(vectors.request, { signal: controller.signal })))
      .rejects.toBeInstanceOf(ProviderCancelledError)
    expect(fetch).not.toHaveBeenCalled()
  })

  it('honors the configured timeout for completion requests', async () => {
    const fetch = vi.fn(async (_input: string | URL | Request, init?: RequestInit) => await new Promise<Response>((_resolve, reject) => {
      init?.signal?.addEventListener('abort', () => reject(new Error('aborted')), { once: true })
    }))
    vi.stubGlobal('fetch', fetch as unknown as typeof globalThis.fetch)
    await expect(fixtureAdapter({ timeoutMs: 5 }).complete(request())).rejects.toThrow('timed out')
  })
})
