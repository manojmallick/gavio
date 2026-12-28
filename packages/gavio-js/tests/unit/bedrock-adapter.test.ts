import { readFileSync } from 'node:fs'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Gateway } from '../../src/gateway.js'
import {
  ConfigurationError,
  ProviderCancelledError,
  ProviderError,
  ProviderUnavailableError,
  RateLimitError,
  ResidencyPolicyBlockedError,
  ServerError,
} from '../../src/errors.js'
import { GavioRequest } from '../../src/request.js'
import { evaluateResidency } from '../../src/residency.js'
import { Provider } from '../../src/types.js'
import { buildAdapter, withEndpointRegions } from '../../src/providers/index.js'
import { bedrockAdapter, fromProviderResponse, toProviderPayload } from '../../src/providers/bedrock.js'

const vectors = JSON.parse(readFileSync(
  new URL('../../../../test-vectors/provider-adapters/v4.1-fadp04-bedrock.json', import.meta.url),
  'utf8',
)) as Record<string, any>
const token = 'fixture-bedrock-secret'

function request(model = vectors.request.model, init: Partial<ConstructorParameters<typeof GavioRequest>[0]> = {}): GavioRequest {
  return new GavioRequest({
    messages: [{ role: 'user', content: 'Hello' }],
    model,
    provider: Provider.BEDROCK,
    ...init,
  })
}

function adapter(options: { baseUrl?: string; timeoutMs?: number } = {}) {
  return bedrockAdapter({
    bearerToken: token,
    region: vectors.request.region,
    baseUrl: options.baseUrl,
    timeoutMs: options.timeoutMs,
  })
}

function stubJson(payload: Record<string, unknown>, status = 200): ReturnType<typeof vi.fn> {
  const fetchMock = vi.fn(async () => new Response(JSON.stringify(payload), {
    status,
    headers: { 'Content-Type': 'application/json', 'x-amzn-requestid': 'bedrock-fixture-id' },
  }))
  vi.stubGlobal('fetch', fetchMock as unknown as typeof fetch)
  return fetchMock
}

afterEach(() => vi.unstubAllGlobals())

describe('AWS Bedrock Converse adapter', () => {
  it('implements the shared success vector and keeps the AWS request ID', async () => {
    const fetchMock = stubJson(vectors.successResponse)
    const result = await adapter().complete(request())
    expect(result.content).toBe(vectors.expectedResponse.content)
    expect(result.finishReason).toBe(vectors.expectedResponse.finishReason)
    expect(result.usage.promptTokens).toBe(vectors.expectedResponse.promptTokens)
    expect(result.usage.completionTokens).toBe(vectors.expectedResponse.completionTokens)
    expect(result.metadata['usageBasis']).toBe('provider-reported')
    expect(result.metadata['providerRequestId']).toBe('bedrock-fixture-id')
    const [url, init] = fetchMock.mock.calls[0]!
    expect(String(url)).toContain('/model/anthropic.claude-3-5-haiku-20241022-v1%3A0/converse')
    expect((init as RequestInit).headers).toMatchObject({ Authorization: `Bearer ${token}` })
  })

  it('maps every shared native finish reason', () => {
    for (const testCase of vectors.finishReasonCases) {
      expect(fromProviderResponse({ ...vectors.successResponse, stopReason: testCase.native }).finishReason)
        .toBe(testCase.expected)
    }
  })

  it('maps shared request, tools, tool results and Converse tool calls', () => {
    const requestVector = vectors.request
    const plain = request(requestVector.model, {
      messages: requestVector.messages,
      options: { temperature: requestVector.temperature, maxTokens: requestVector.maxTokens },
    })
    expect(toProviderPayload(plain)).toEqual(vectors.expectedRequest)
    const toolVector = vectors.toolRequest
    const tools = request(toolVector.model, {
      messages: toolVector.messages,
      tools: toolVector.tools,
      toolChoice: toolVector.toolChoice,
    })
    expect(toProviderPayload(tools)).toEqual(vectors.expectedToolRequest)
    const completion = fromProviderResponse(vectors.toolResponse)
    expect(completion.content).toBe(vectors.expectedToolResponse.content)
    expect(completion.toolCalls.map((call) => call.toJSON())).toEqual(vectors.expectedToolResponse.toolCalls)
    expect(completion.finishReason).toBe(vectors.expectedToolResponse.finishReason)
  })

  it('marks absent provider usage as unknown', async () => {
    stubJson(vectors.missingUsageResponse)
    const result = await adapter().complete(request())
    expect(result.metadata['usageBasis']).toBe('unknown')
    expect(result.metadata['gavioCostAssessment']).toMatchObject({ status: 'unknown', amountUsd: null })
  })

  it('applies model-aware geographic residency and fails closed for global profiles', () => {
    for (const testCase of vectors.regionCases) {
      const current = bedrockAdapter({ bearerToken: token, region: testCase.region })
      const regions = current.endpointRegionsFor(request(testCase.model))
      expect(regions).toEqual(testCase.endpointRegions)
      expect(evaluateResidency('eu', regions)?.allowed).toBe(testCase.euAllowed)
      expect(evaluateResidency(['eu-west-1'], regions)?.allowed).toBe(testCase.exactEuWest1Allowed)
    }
    const bedrock = bedrockAdapter({ bearerToken: token, region: 'eu-west-1' })
    const wrapped = withEndpointRegions(bedrock, [{ id: 'eu-west-1', jurisdiction: 'eu' }])
    expect(wrapped.endpointRegionsFor?.(request('global.anthropic.claude-test'))).toEqual([])
  })

  it('keeps custom endpoints unknown and rejects direct model ARN region mismatches before dispatch', async () => {
    const customEndpoint = bedrockAdapter({ bearerToken: token, region: 'eu-west-1', baseUrl: 'https://proxy.invalid' })
    expect(customEndpoint.endpointRegionsFor(request())).toEqual([])

    const fetchMock = stubJson(vectors.successResponse)
    const modelArn = 'arn:aws:bedrock:us-east-1:123456789012:foundation-model/anthropic.claude-test'
    expect(adapter().endpointRegionsFor(request(modelArn))).toEqual([])
    await expect(adapter().complete(request(modelArn))).rejects.toThrow(/does not match/)
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('blocks global-profile EU requests before fetch', async () => {
    const fetchMock = stubJson(vectors.successResponse)
    const gateway = new Gateway({
      adapter: adapter(),
      model: 'global.anthropic.claude-3-5-haiku-20241022-v1:0',
    })
    await expect(gateway.complete({ messages: [{ role: 'user', content: 'Hello' }], residency: 'eu' }))
      .rejects.toBeInstanceOf(ResidencyPolicyBlockedError)
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('registers Bedrock but requires an explicit model, token and region', () => {
    expect(buildAdapter(Provider.BEDROCK).providerName).toBe('bedrock')
    expect(() => new Gateway({ provider: Provider.BEDROCK }).model).toThrow(ConfigurationError)
    expect(() => bedrockAdapter({ region: 'eu-west-1' }).headers()).toThrow(/AWS_BEARER_TOKEN_BEDROCK/)
    expect(() => bedrockAdapter({ bearerToken: token }).headers()).toThrow(/AWS region/)
  })

  it('rejects streaming, image and non-text inputs without fetch', async () => {
    const fetchMock = stubJson(vectors.successResponse)
    const current = adapter()
    await expect(current.stream!(request())[Symbol.asyncIterator]().next())
      .rejects.toThrow('bedrock does not support streaming')
    await expect(current.complete(request(vectors.request.model, { images: [new Uint8Array([1])] })))
      .rejects.toThrow(/image inputs/)
    expect(() => toProviderPayload(request(vectors.request.model, {
      messages: [{ role: 'user', content: [{ image: 'encoded' }] as unknown as string }],
    }))).toThrow(/text message content only/)
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('rejects Prompt Management ARNs before fetch', async () => {
    const fetchMock = stubJson(vectors.successResponse)
    const modelArn = 'arn:aws:bedrock:eu-west-1:123456789012:prompt/ABCDEFGHIJ:1'
    expect(() => toProviderPayload(request(modelArn))).toThrow(/Prompt Management ARNs/)
    await expect(adapter().complete(request(modelArn))).rejects.toThrow(/Prompt Management ARNs/)
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it.each([
    [401, ProviderUnavailableError],
    [403, ProviderUnavailableError],
    [429, RateLimitError],
    [500, ServerError],
  ] as const)('maps HTTP %s without exposing token or body', async (status, errorType) => {
    stubJson({ message: token }, status)
    const failure = await adapter().complete(request()).catch((error: unknown) => error)
    expect(failure).toBeInstanceOf(errorType)
    expect(String(failure)).not.toContain(token)
    expect((failure as ProviderError).providerRequestId).toBe('bedrock-fixture-id')
  })

  it('propagates timeout and cancellation as separate outcomes', async () => {
    const timeoutFetch = vi.fn((_url: string | URL | Request, init?: RequestInit) => new Promise<Response>((_resolve, reject) => {
      init?.signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), { once: true })
    }))
    vi.stubGlobal('fetch', timeoutFetch as unknown as typeof fetch)
    await expect(adapter({ timeoutMs: 10 }).complete(request())).rejects.toThrow(/timed out/)

    const controller = new AbortController()
    const cancelFetch = vi.fn((_url: string | URL | Request, init?: RequestInit) => new Promise<Response>((_resolve, reject) => {
      init?.signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), { once: true })
    }))
    vi.stubGlobal('fetch', cancelFetch as unknown as typeof fetch)
    const pending = adapter().complete(request(vectors.request.model, { signal: controller.signal }))
    await vi.waitFor(() => expect(cancelFetch).toHaveBeenCalled())
    controller.abort()
    await expect(pending).rejects.toMatchObject({ providerDispatched: true })
    await expect(pending).rejects.toBeInstanceOf(ProviderCancelledError)
  })
})
