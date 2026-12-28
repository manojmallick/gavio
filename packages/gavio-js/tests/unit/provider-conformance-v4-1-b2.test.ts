import { readFileSync } from 'node:fs'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Gateway } from '../../src/gateway.js'
import {
  ProviderCancelledError,
  ProviderUnavailableError,
  RateLimitError,
  ResidencyPolicyBlockedError,
  ServerError,
} from '../../src/errors.js'
import { GavioRequest } from '../../src/request.js'
import { PricingProvider } from '../../src/pricing.js'
import type { ProviderAdapter } from '../../src/providers/base.js'
import { anthropicAdapter } from '../../src/providers/anthropic.js'
import { azureOpenaiAdapter } from '../../src/providers/azure-openai.js'
import { geminiAdapter } from '../../src/providers/gemini.js'
import { ollamaAdapter } from '../../src/providers/ollama.js'
import { openaiAdapter } from '../../src/providers/openai.js'
import { openrouterAdapter } from '../../src/providers/openrouter.js'
import { withEndpointRegions } from '../../src/providers/region-aware.js'

interface ProviderCase {
  provider: string
  model: string
  response: Record<string, unknown>
  expected: {
    content: string
    promptTokens: number
    completionTokens: number
    modelVersion: string
  }
}

const vectors = JSON.parse(readFileSync(
  new URL('../../../../test-vectors/provider-adapters/v4.1-b2.json', import.meta.url),
  'utf8',
)) as { successCases: ProviderCase[] }

function adapterFor(testCase: ProviderCase, timeoutMs?: number, pricing?: PricingProvider): ProviderAdapter {
  const timeout = timeoutMs === undefined ? {} : { timeoutMs }
  const rates = pricing === undefined ? {} : { pricing }
  switch (testCase.provider) {
    case 'openai':
      return openaiAdapter({ apiKey: 'offline', baseUrl: 'http://fixture.invalid/v1', ...timeout, ...rates })
    case 'anthropic':
      return anthropicAdapter({ apiKey: 'offline', baseUrl: 'http://fixture.invalid/v1', ...timeout, ...rates })
    case 'gemini':
      return geminiAdapter({ apiKey: 'offline', baseUrl: 'http://fixture.invalid', ...timeout, ...rates })
    case 'azure_openai':
      return azureOpenaiAdapter({
        apiKey: 'offline',
        endpoint: 'http://fixture.invalid',
        deployment: 'b2-deployment',
        apiVersion: '2026-01-01',
        ...timeout,
        ...rates,
      })
    case 'openrouter':
      return openrouterAdapter({ apiKey: 'offline', baseUrl: 'http://fixture.invalid/api/v1', ...timeout, ...rates })
    case 'ollama':
      return ollamaAdapter({ baseUrl: 'http://fixture.invalid', ...timeout, ...rates })
    default:
      throw new Error(`Unknown B2 provider ${testCase.provider}`)
  }
}

function requestFor(testCase: ProviderCase): GavioRequest {
  return new GavioRequest({
    messages: [{ role: 'user', content: 'B2 fixture prompt' }],
    model: testCase.model,
    provider: testCase.provider,
  })
}

function withoutUsage(testCase: ProviderCase): Record<string, unknown> {
  const response = structuredClone(testCase.response)
  if (['openai', 'azure_openai', 'openrouter', 'anthropic'].includes(testCase.provider)) {
    delete response['usage']
  } else if (testCase.provider === 'gemini') {
    delete response['usageMetadata']
  } else {
    delete response['prompt_eval_count']
    delete response['eval_count']
  }
  return response
}

function stubResponse(payload: Record<string, unknown>): void {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(payload), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })) as unknown as typeof fetch)
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('v4.1 B2 current provider response vectors', () => {
  it.each(vectors.successCases)('$provider normalizes a local scripted response', async (testCase) => {
    stubResponse(testCase.response)
    const response = await adapterFor(testCase).complete(requestFor(testCase))

    expect(response.content).toBe(testCase.expected.content)
    expect(response.usage.promptTokens).toBe(testCase.expected.promptTokens)
    expect(response.usage.completionTokens).toBe(testCase.expected.completionTokens)
    expect(response.modelVersion).toBe(testCase.expected.modelVersion)
    expect(response.metadata['usageBasis']).toBe('provider-reported')
    expect(response.metadata['gavioCostAssessment']).toMatchObject({
      status: expect.any(String),
    })
  })

  it.each(vectors.successCases)('$provider preserves absent usage as unknown', async (testCase) => {
    stubResponse(withoutUsage(testCase))
    const response = await adapterFor(testCase).complete(requestFor(testCase))

    expect(response.metadata['usageBasis']).toBe('unknown')
    expect(response.metadata['gavioCostAssessment']).toMatchObject({
      status: 'unknown',
      amount: null,
      amountUsd: null,
      reason: 'provider-usage-unavailable',
    })
  })

  it.each(vectors.successCases.flatMap((testCase) => [
    { testCase, scenario: 'stream.delta' },
    { testCase, scenario: 'stream.terminal-usage' },
  ]))('$testCase.provider rejects $scenario before dispatch', async ({ testCase }) => {
    const adapter = adapterFor(testCase)
    await expect(async () => {
      for await (const _delta of adapter.stream!(requestFor(testCase))) {
        // A text delta would mean the provider path started streaming.
      }
    }).rejects.toThrow(`${testCase.provider} does not support streaming`)
  })

  it.each(vectors.successCases)('$provider rejects unsupported embeddings before dispatch', (testCase) => {
    const adapter = adapterFor(testCase)
    return expect(adapter.embed!(requestFor(testCase))).rejects.toThrow(
      `${testCase.provider} does not support embeddings`,
    )
  })

  it.each(vectors.successCases)('$provider denies an unknown region before dispatch', async (testCase) => {
    const fetch = vi.fn()
    vi.stubGlobal('fetch', fetch)
    const gateway = new Gateway({ adapter: adapterFor(testCase), model: testCase.model })

    await expect(gateway.complete({
      messages: [{ role: 'user', content: 'B2 fixture prompt' }],
      residency: 'eu',
    })).rejects.toBeInstanceOf(ResidencyPolicyBlockedError)

    expect(fetch).not.toHaveBeenCalled()
  })

  it.each(vectors.successCases)('$provider denies a disallowed region before dispatch', async (testCase) => {
    const fetch = vi.fn()
    vi.stubGlobal('fetch', fetch)
    const adapter = withEndpointRegions(adapterFor(testCase), [
      { id: 'us-east-1', jurisdiction: 'us' },
    ])
    const gateway = new Gateway({ adapter, model: testCase.model })

    await expect(gateway.complete({
      messages: [{ role: 'user', content: 'B2 fixture prompt' }],
      residency: 'eu',
    })).rejects.toBeInstanceOf(ResidencyPolicyBlockedError)

    expect(fetch).not.toHaveBeenCalled()
  })

  it.each(vectors.successCases)('$provider keeps known and unknown pricing explicit', async (testCase) => {
    stubResponse(testCase.response)
    const pricing = new PricingProvider({
      [testCase.expected.modelVersion]: ['0.001', '0.002'],
    })
    const priced = await adapterFor(testCase, undefined, pricing).complete(requestFor(testCase))
    const pricedAssessment = priced.metadata['gavioCostAssessment'] as Record<string, unknown>
    expect(pricedAssessment['status']).toBe('priced')
    expect(pricedAssessment['amountUsd']).not.toBeNull()
    expect(pricedAssessment['resolutionSource']).toBe('caller-override')

    const unpricedPayload = structuredClone(testCase.response)
    if (testCase.provider === 'gemini') unpricedPayload['modelVersion'] = 'b2-unpriced-model'
    else unpricedPayload['model'] = 'b2-unpriced-model'
    stubResponse(unpricedPayload)
    const unpriced = await adapterFor(testCase).complete(requestFor(testCase))
    const unpricedAssessment = unpriced.metadata['gavioCostAssessment'] as Record<string, unknown>
    expect(unpricedAssessment['status']).toBe('unknown')
    expect(unpricedAssessment['amountUsd']).toBeNull()
  })

  it.each(vectors.successCases.flatMap((testCase) => [
    { testCase, status: 401, errorType: ProviderUnavailableError },
    { testCase, status: 429, errorType: RateLimitError },
    { testCase, status: 500, errorType: ServerError },
  ]))('$testCase.provider maps HTTP $status with local fetch', async ({ testCase, status, errorType }) => {
    const fetch = vi.fn(async () => new Response('{"error":"scripted"}', {
      status,
      headers: { 'x-request-id': 'b2-scripted-request' },
    }))
    vi.stubGlobal('fetch', fetch as unknown as typeof globalThis.fetch)

    const error = await adapterFor(testCase).complete(requestFor(testCase)).catch((caught: unknown) => caught)
    expect(error).toBeInstanceOf(errorType)
    expect(error).toMatchObject({ statusCode: status, providerRequestId: 'b2-scripted-request' })
    expect(fetch).toHaveBeenCalledTimes(1)
  })

  it.each(vectors.successCases)('$provider enforces a local HTTP timeout', async (testCase) => {
    const fetch = vi.fn((
      _url: Parameters<typeof globalThis.fetch>[0],
      init?: Parameters<typeof globalThis.fetch>[1],
    ) => new Promise<Response>((_resolve, reject) => {
      const signal = init?.signal
      if (!signal) {
        reject(new Error('missing timeout signal'))
        return
      }
      signal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')), { once: true })
    }))
    vi.stubGlobal('fetch', fetch as unknown as typeof globalThis.fetch)

    await expect(adapterFor(testCase, 1).complete(requestFor(testCase)))
      .rejects.toBeInstanceOf(ProviderUnavailableError)
    expect(fetch).toHaveBeenCalledTimes(1)
  })

  it.each(vectors.successCases)('$provider cancellation before dispatch sends no request', async (testCase) => {
    const fetch = vi.fn()
    vi.stubGlobal('fetch', fetch)
    const controller = new AbortController()
    controller.abort()
    const gateway = new Gateway({ adapter: adapterFor(testCase), model: testCase.model })

    const error = await gateway.complete({
      messages: [{ role: 'user', content: 'B2 fixture prompt' }],
      signal: controller.signal,
    }).catch((caught: unknown) => caught)

    expect(error).toBeInstanceOf(ProviderCancelledError)
    expect(error).toMatchObject({
      providerDispatched: false,
      costAssessment: { status: 'not-applicable' },
    })
    expect(fetch).not.toHaveBeenCalled()
  })

  it.each(vectors.successCases)('$provider cancellation after dispatch reports unknown spend', async (testCase) => {
    const fetch = vi.fn((
      _url: Parameters<typeof globalThis.fetch>[0],
      init?: Parameters<typeof globalThis.fetch>[1],
    ) => new Promise<Response>((_resolve, reject) => {
      const signal = init?.signal
      if (!signal) {
        reject(new Error('missing cancellation signal'))
        return
      }
      signal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')), { once: true })
    }))
    vi.stubGlobal('fetch', fetch as unknown as typeof globalThis.fetch)
    const controller = new AbortController()
    const gateway = new Gateway({ adapter: adapterFor(testCase), model: testCase.model })
    const call = gateway.complete({
      messages: [{ role: 'user', content: 'B2 fixture prompt' }],
      signal: controller.signal,
    })

    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(1))
    controller.abort()
    const error = await call.catch((caught: unknown) => caught)

    expect(error).toBeInstanceOf(ProviderCancelledError)
    expect(error).toMatchObject({
      providerDispatched: true,
      costAssessment: {
        status: 'unknown',
        amountUsd: null,
        reason: 'provider-acceptance-unknown',
      },
    })
  })
})
