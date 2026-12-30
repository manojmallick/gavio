import { afterEach, describe, expect, it, vi } from 'vitest'
import { RateLimitError } from '../../src/errors.js'
import { postJson } from '../../src/providers/http.js'
import { providerRetryAfterMs } from '../../src/providers/rate-limit-feedback.js'

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('provider HTTP diagnostics', () => {
  it('keeps response request ID and status with a successful payload', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{"ok":true}', {
      status: 200,
      headers: { 'x-request-id': 'provider-123' },
    })))

    await expect(postJson('https://provider.invalid', {}, {})).resolves.toEqual({
      ok: true,
      __gavioProviderRequestId: 'provider-123',
      __gavioProviderStatusCode: 200,
    })
  })

  it('attaches status and provider request ID to HTTP errors', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('rate limited', {
      status: 429,
      headers: { 'request-id': 'provider-429' },
    })))

    const error = await postJson('https://provider.invalid', {}, {}).catch((caught: unknown) => caught)
    expect(error).toBeInstanceOf(RateLimitError)
    expect(error).toMatchObject({ statusCode: 429, providerRequestId: 'provider-429' })
  })

  it('normalizes retry-after and provider reset hints without retaining raw headers', () => {
    const now = Date.parse('2026-12-30T17:00:00Z')
    expect(providerRetryAfterMs(new Headers({ 'retry-after': '2' }), now)).toBe(2000)
    expect(providerRetryAfterMs(new Headers({ 'retry-after': 'Wed, 30 Dec 2026 17:00:10 GMT' }), now)).toBe(10000)
    expect(providerRetryAfterMs(new Headers({ 'x-ratelimit-reset-requests': '1s', 'retry-after-ms': '1250' }), now)).toBe(1250)
    expect(providerRetryAfterMs(new Headers({ 'anthropic-ratelimit-requests-reset': '2026-12-30T17:00:03Z' }), now)).toBe(3000)
    expect(providerRetryAfterMs(new Headers({ 'retry-after': 'not-a-delay' }), now)).toBeUndefined()
  })

  it('attaches normalized timing feedback to rate-limit errors', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('limited', {
      status: 429,
      headers: { 'retry-after': '1.25' },
    })))
    const error = await postJson('https://provider.invalid', {}, {}).catch((caught: unknown) => caught)
    expect(error).toBeInstanceOf(RateLimitError)
    expect(error).toMatchObject({ retryAfterMs: 1250 })
  })
})
