import { describe, it, expect, vi } from 'vitest'
import {
  retryInterceptor,
  timeoutPolicy,
  fallbackChain,
} from '../../src/interceptors/reliability/index.js'
import { InterceptorContext } from '../../src/context.js'
import { GavioRequest } from '../../src/request.js'
import { GavioResponse } from '../../src/response.js'
import {
  ProviderCancelledError,
  ServerError,
  RateLimitError,
  TimeoutError,
  ProviderError,
} from '../../src/errors.js'
import { mockProvider } from '../../src/providers/mock.js'

function req(provider = 'mock', model = 'mock'): GavioRequest {
  return new GavioRequest({
    messages: [{ role: 'user', content: 'hi' }],
    model,
    provider,
  })
}
const ctx = (r: GavioRequest) => new InterceptorContext({ traceId: r.traceId })
const ok = (r: GavioRequest) =>
  new GavioResponse({ traceId: r.traceId, content: 'ok', model: r.model, provider: 'mock' })

describe('retryInterceptor', () => {
  it('succeeds after transient failures', async () => {
    let calls = 0
    const delays: number[] = []
    const policy = retryInterceptor({
      maxAttempts: 3,
      jitter: false,
      sleep: async (ms) => { delays.push(ms) },
    })
    const r = req()
    const requestContext = ctx(r)
    const res = await policy.around(r, requestContext, async (request) => {
      calls += 1
      if (calls < 3) {
        throw new ServerError('5xx', { statusCode: 503, providerRequestId: `req-${calls}` })
      }
      return ok(request)
    })
    expect(calls).toBe(3)
    expect(res.content).toBe('ok')
    expect(requestContext.retryCount).toBe(2)
    expect(requestContext.retryCauses).toEqual([
      {
        attempt: 1,
        errorType: 'ServerError',
        statusCode: 503,
        providerRequestId: 'req-1',
        retrying: true,
        delayMs: 500,
      },
      {
        attempt: 2,
        errorType: 'ServerError',
        statusCode: 503,
        providerRequestId: 'req-2',
        retrying: true,
        delayMs: 1000,
      },
    ])
    expect(delays).toEqual([500, 1000])
  })

  it('exhausts attempts and rethrows the last error', async () => {
    let calls = 0
    const policy = retryInterceptor({ maxAttempts: 2, jitter: false, sleep: async () => {} })
    const r = req()
    const requestContext = ctx(r)
    await expect(
      policy.around(r, requestContext, async () => {
        calls += 1
        throw new RateLimitError('429', { statusCode: 429, providerRequestId: 'req-final' })
      }),
    ).rejects.toBeInstanceOf(RateLimitError)
    expect(calls).toBe(2)
    expect(requestContext.retryCauses).toEqual([
      {
        attempt: 1,
        errorType: 'RateLimitError',
        statusCode: 429,
        providerRequestId: 'req-final',
        retrying: true,
        delayMs: 500,
      },
      {
        attempt: 2,
        errorType: 'RateLimitError',
        statusCode: 429,
        providerRequestId: 'req-final',
        retrying: false,
      },
    ])
  })

  it('does not retry a non-transient error', async () => {
    let calls = 0
    const policy = retryInterceptor({ maxAttempts: 3, jitter: false, sleep: async () => {} })
    const r = req()
    await expect(
      policy.around(r, ctx(r), async () => {
        calls += 1
        throw new Error('non-transient')
      }),
    ).rejects.toThrow('non-transient')
    expect(calls).toBe(1)
  })

  it('honors and records a provider-directed retry delay', async () => {
    let calls = 0
    let now = 0
    const delays: number[] = []
    const policy = retryInterceptor({
      maxAttempts: 2,
      maxProviderDelayMs: 1000,
      jitter: false,
      now: () => now,
      sleep: async (ms) => {
        delays.push(ms)
        now += ms
      },
    })
    const r = req()
    const requestContext = ctx(r)
    const result = await policy.around(r, requestContext, async (request) => {
      calls += 1
      if (calls === 1) throw new RateLimitError('limited', { statusCode: 429, retryAfterMs: 250 })
      return ok(request)
    })
    expect(result.content).toBe('ok')
    expect(calls).toBe(2)
    expect(delays).toEqual([250])
    expect(requestContext.retryCauses[0]).toMatchObject({
      errorType: 'RateLimitError',
      providerRetryAfterMs: 250,
      delayMs: 250,
      retrying: true,
    })
  })

  it('shares a provider cooldown with later calls in the same scope', async () => {
    let now = 0
    const pending: Array<{ ms: number; release: () => void }> = []
    const policy = retryInterceptor({
      maxAttempts: 2,
      maxProviderDelayMs: 1000,
      jitter: false,
      now: () => now,
      sleep: async (ms) => new Promise<void>((resolve) => pending.push({ ms, release: resolve })),
    })
    const firstRequest = req()
    let firstCalls = 0
    const first = policy.around(firstRequest, ctx(firstRequest), async (request) => {
      firstCalls += 1
      if (firstCalls === 1) throw new RateLimitError('limited', { retryAfterMs: 100 })
      return ok(request)
    })
    await vi.waitFor(() => expect(pending).toHaveLength(1))

    const secondRequest = req()
    let secondCalls = 0
    const second = policy.around(secondRequest, ctx(secondRequest), async (request) => {
      secondCalls += 1
      return ok(request)
    })
    await vi.waitFor(() => expect(pending).toHaveLength(2))
    expect(secondCalls).toBe(0)
    expect(pending.map(({ ms }) => ms)).toEqual([100, 200])

    now = 100
    pending[0]!.release()
    await first
    expect(firstCalls).toBe(2)
    expect(secondCalls).toBe(0)
    now = 200
    pending[1]!.release()
    await second
    expect(secondCalls).toBe(1)
  })

  it('keeps cooldowns isolated by provider and model', async () => {
    let now = 0
    const delays: number[] = []
    const policy = retryInterceptor({
      maxAttempts: 2,
      jitter: false,
      now: () => now,
      sleep: async (ms) => {
        delays.push(ms)
        now += ms
      },
    })
    const limitedRequest = req()
    let limitedCalls = 0
    await policy.around(limitedRequest, ctx(limitedRequest), async (request) => {
      limitedCalls += 1
      if (limitedCalls === 1) throw new RateLimitError('limited', { retryAfterMs: 100 })
      return ok(request)
    })

    const separateRequest = req('openai', 'other-model')
    await policy.around(separateRequest, ctx(separateRequest), async (request) => ok(request))
    expect(delays).toEqual([100])
  })

  it('does not retry above the configured provider-delay cap', async () => {
    let calls = 0
    const policy = retryInterceptor({ maxAttempts: 3, maxProviderDelayMs: 100, jitter: false })
    const request = req()
    const requestContext = ctx(request)
    await expect(policy.around(request, requestContext, async () => {
      calls += 1
      throw new RateLimitError('wait longer', { retryAfterMs: 101 })
    })).rejects.toBeInstanceOf(RateLimitError)
    expect(calls).toBe(1)
    expect(requestContext.retryCauses[0]).toMatchObject({ retrying: false, providerRetryAfterMs: 101 })
  })

  it('cancels while waiting for provider feedback', async () => {
    const controller = new AbortController()
    const request = new GavioRequest({
      messages: [{ role: 'user', content: 'hi' }],
      model: 'mock',
      provider: 'mock',
      signal: controller.signal,
    })
    let waiting = false
    const policy = retryInterceptor({
      maxAttempts: 2,
      jitter: false,
      sleep: async () => {
        waiting = true
        await new Promise<void>(() => {})
      },
    })
    const result = policy.around(request, ctx(request), async () => {
      throw new RateLimitError('limited', { retryAfterMs: 10_000 })
    })
    await vi.waitFor(() => expect(waiting).toBe(true))
    controller.abort()
    await expect(result).rejects.toBeInstanceOf(ProviderCancelledError)
  })
})

describe('timeoutPolicy', () => {
  it('passes through a fast call', async () => {
    const policy = timeoutPolicy({ timeoutSeconds: 1 })
    const r = req()
    const res = await policy.around(r, ctx(r), async (request) => ok(request))
    expect(res.content).toBe('ok')
  })

  it('throws TimeoutError when the call is too slow', async () => {
    const policy = timeoutPolicy({ timeoutSeconds: 0.05 })
    const r = req()
    await expect(
      policy.around(r, ctx(r), async (request) => {
        await new Promise((res) => setTimeout(res, 200))
        return ok(request)
      }),
    ).rejects.toBeInstanceOf(TimeoutError)
  })
})

describe('fallbackChain', () => {
  it('falls back to a secondary adapter on provider error', async () => {
    const fallback = mockProvider({ response: 'from fallback' })
    const policy = fallbackChain({ fallbacks: [fallback] })
    const r = req()
    const res = await policy.around(r, ctx(r), async () => {
      throw new ProviderError('primary down')
    })
    expect(res.content).toBe('from fallback')
    expect(res.provider).toBe('mock')
  })

  it('returns the primary result when it succeeds', async () => {
    const policy = fallbackChain({ fallbacks: [mockProvider({ response: 'fb' })] })
    const r = req()
    const res = await policy.around(r, ctx(r), async (request) => ok(request))
    expect(res.content).toBe('ok')
  })

  it('rethrows non-provider errors without falling back', async () => {
    const policy = fallbackChain({ fallbacks: [mockProvider()] })
    const r = req()
    await expect(
      policy.around(r, ctx(r), async () => {
        throw new Error('logic bug')
      }),
    ).rejects.toThrow('logic bug')
  })
})
