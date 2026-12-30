/** Tiny JSON-over-HTTP helper built on native fetch (keeps core dependency-free). */

import {
  ProviderCancelledError,
  ProviderError,
  ProviderUnavailableError,
  RateLimitError,
  ServerError,
} from '../errors.js'
import { providerRetryAfterMs } from './rate-limit-feedback.js'

/**
 * POST `payload` as JSON and return the parsed response.
 *
 * Maps HTTP status families onto Gavio's transient error types so the
 * retry/fallback policies can react.
 */
export async function postJson(
  url: string,
  payload: unknown,
  headers: Record<string, string>,
  timeoutSeconds = 30.0,
  signal?: AbortSignal | null,
  includeErrorBody = true,
): Promise<Record<string, unknown>> {
  if (signal?.aborted) throw new ProviderCancelledError(false)
  const controller = new AbortController()
  let timedOut = false
  let providerDispatched = false
  const timer = setTimeout(() => {
    timedOut = true
    controller.abort()
  }, timeoutSeconds * 1000)
  const abortFromCaller = (): void => controller.abort(signal?.reason)
  signal?.addEventListener('abort', abortFromCaller, { once: true })
  try {
    providerDispatched = true
    const resp = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...headers },
      body: JSON.stringify(payload),
      signal: controller.signal,
    })
    if (!resp.ok) {
      const providerRequestId = responseRequestId(resp.headers)
      const body = includeErrorBody
        ? (await resp.text().catch(() => '')).slice(0, 200)
        : 'provider rejected the request'
      if (resp.status === 429) {
        throw new RateLimitError(`429 from provider: ${body}`, {
          statusCode: resp.status,
          providerRequestId,
          retryAfterMs: providerRetryAfterMs(resp.headers),
        })
      }
      if (resp.status >= 500) {
        throw new ServerError(`${resp.status} from provider: ${body}`, { statusCode: resp.status, providerRequestId })
      }
      throw new ProviderUnavailableError(`${resp.status} from provider: ${body}`, {
        statusCode: resp.status,
        providerRequestId,
      })
    }

    const data = (await resp.json()) as Record<string, unknown>
    const providerRequestId = responseRequestId(resp.headers)
    if (providerRequestId) data['__gavioProviderRequestId'] = providerRequestId
    data['__gavioProviderStatusCode'] = resp.status
    return data
  } catch (error) {
    if (signal?.aborted) throw new ProviderCancelledError(providerDispatched)
    if (error instanceof ProviderError) throw error
    if (timedOut) throw new ProviderUnavailableError('provider request timed out')
    const reason = error instanceof Error ? error.message : String(error)
    throw new ProviderUnavailableError(`network error: ${reason}`)
  } finally {
    clearTimeout(timer)
    signal?.removeEventListener('abort', abortFromCaller)
  }
}

/** Normalize common provider request-ID headers without retaining other headers. */
function responseRequestId(headers: Headers): string | undefined {
  for (const name of ['x-request-id', 'request-id', 'anthropic-request-id', 'x-goog-request-id', 'x-ms-request-id', 'x-amzn-requestid']) {
    const value = headers.get(name)?.trim()
    if (value) return value.slice(0, 512)
  }
  return undefined
}
