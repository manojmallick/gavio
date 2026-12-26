import { afterEach, describe, expect, it, vi } from 'vitest'
import { RateLimitError } from '../../src/errors.js'
import { postJson } from '../../src/providers/http.js'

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
})
