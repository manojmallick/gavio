/** Mistral La Plateforme native Chat Completions adapter. */

import { ConfigurationError, ProviderCancelledError, ProviderError, ProviderUnavailableError, RateLimitError, ServerError } from '../errors.js'
import type { PricingProvider } from '../pricing.js'
import type { GavioRequest } from '../request.js'
import type { GavioResponse } from '../response.js'
import type { EndpointRegion } from '../residency.js'
import type { ProviderCompletion, Wire } from '../tool-calling.js'
import { BaseProviderAdapter } from './base.js'
import { postJson } from './http.js'
import { providerRetryAfterMs } from './rate-limit-feedback.js'
import { fromProviderResponse as fromChatCompletion, toProviderPayload as toChatCompletion } from './openai.js'

const BASE_URLS = {
  global: 'https://api.mistral.ai/v1',
  eu: 'https://api.eu.mistral.ai/v1',
  us: 'https://api.us.mistral.ai/v1',
} as const

export type MistralRegion = keyof typeof BASE_URLS

export interface MistralAdapterOptions {
  apiKey?: string
  /** Select a documented Mistral endpoint when baseUrl is omitted. Defaults to global. */
  region?: MistralRegion
  /** Override the API base URL. Arbitrary URLs have unknown processing location. */
  baseUrl?: string
  timeoutMs?: number
  pricing?: PricingProvider
}

/** Build the native Mistral Chat Completions request body. */
export function toProviderPayload(request: GavioRequest): Wire {
  return toChatCompletion(request)
}

/** Parse a native Mistral Chat Completions response into the shared wire contract. */
export function fromProviderResponse(payload: Wire): ProviderCompletion {
  return fromChatCompletion(payload)
}

function officialRegion(baseUrl: string): MistralRegion | null {
  try {
    const url = new URL(baseUrl)
    if (url.protocol !== 'https:' || url.username || url.password || url.port || url.search || url.hash) return null
    if (url.pathname.replace(/\/+$/, '') !== '/v1') return null
    if (url.hostname === 'api.eu.mistral.ai') return 'eu'
    if (url.hostname === 'api.us.mistral.ai') return 'us'
    if (url.hostname === 'api.mistral.ai') return 'global'
  } catch {
    return null
  }
  return null
}

function responseRequestId(headers: Headers): string | undefined {
  for (const name of ['x-request-id', 'request-id']) {
    const value = headers.get(name)?.trim()
    if (value) return value.slice(0, 512)
  }
  return undefined
}

class MistralAdapter extends BaseProviderAdapter {
  private readonly apiKey: string | undefined
  private readonly baseUrl: string
  private readonly timeoutSeconds: number
  readonly endpointRegions: readonly EndpointRegion[]

  constructor(options: MistralAdapterOptions = {}) {
    super(options.pricing)
    const selectedRegion = options.region ?? 'global'
    if (!Object.hasOwn(BASE_URLS, selectedRegion)) {
      throw new ConfigurationError(`unsupported Mistral region '${String(selectedRegion)}'`)
    }
    if (options.baseUrl !== undefined && !options.baseUrl.trim()) {
      throw new ConfigurationError('Mistral baseUrl must not be empty')
    }
    this.baseUrl = (options.baseUrl ?? BASE_URLS[selectedRegion]).trim().replace(/\/+$/, '')
    const detectedRegion = options.baseUrl === undefined ? selectedRegion : officialRegion(this.baseUrl)
    if (options.baseUrl !== undefined && detectedRegion !== null && options.region !== undefined && detectedRegion !== selectedRegion) {
      throw new ConfigurationError('Mistral region does not match the official baseUrl host')
    }
    this.endpointRegions = detectedRegion === 'eu' || detectedRegion === 'us'
      ? [{ id: `mistral:${detectedRegion}`, jurisdiction: detectedRegion }]
      : []
    this.apiKey = options.apiKey ?? process.env['MISTRAL_API_KEY']
    this.timeoutSeconds = (options.timeoutMs ?? 30_000) / 1000
  }

  get providerName(): string {
    return 'mistral'
  }

  private headers(): Record<string, string> {
    if (!this.apiKey) throw new ConfigurationError('MISTRAL_API_KEY not set (pass apiKey or set the env var)')
    return { Authorization: `Bearer ${this.apiKey}` }
  }

  async complete(request: GavioRequest): Promise<GavioResponse> {
    const started = performance.now()
    const response = await postJson(
      `${this.baseUrl}/chat/completions`,
      toProviderPayload(request),
      this.headers(),
      this.timeoutSeconds,
      request.signal,
    )
    return this.buildCompletionResponse(request, fromProviderResponse(response), started)
  }

  async *stream(request: GavioRequest): AsyncIterable<string> {
    if ((request.tools?.length ?? 0) > 0) {
      throw new ConfigurationError('stream() does not support tools yet (streaming tool-call deltas are not implemented); use complete()')
    }
    const payload = { ...toProviderPayload(request), stream: true }
    const controller = new AbortController()
    let timedOut = false
    let dispatched = false
    const timer = setTimeout(() => {
      timedOut = true
      controller.abort()
    }, this.timeoutSeconds * 1000)
    const signal = request.signal
    const abortFromCaller = (): void => controller.abort(signal?.reason)
    signal?.addEventListener('abort', abortFromCaller, { once: true })
    try {
      if (signal?.aborted) throw new ProviderCancelledError(false)
      dispatched = true
      const response = await fetch(`${this.baseUrl}/chat/completions`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...this.headers(), Accept: 'text/event-stream' },
        body: JSON.stringify(payload),
        signal: controller.signal,
      })
      if (!response.ok) {
        const detail = (await response.text().catch(() => '')).slice(0, 200)
        const requestId = responseRequestId(response.headers)
        if (response.status === 429) throw new RateLimitError(`429 from Mistral: ${detail}`, {
          statusCode: response.status,
          providerRequestId: requestId,
          retryAfterMs: providerRetryAfterMs(response.headers),
        })
        if (response.status >= 500) throw new ServerError(`${response.status} from Mistral: ${detail}`, { statusCode: response.status, providerRequestId: requestId })
        throw new ProviderUnavailableError(`${response.status} from Mistral: ${detail}`, { statusCode: response.status, providerRequestId: requestId })
      }
      if (!response.body) throw new ProviderUnavailableError('Mistral streaming response has no body')
      const reader = response.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      let dataLines: string[] = []
      const dispatch = (lines: string[]): Wire | null => {
        if (lines.length === 0) return null
        const data = lines.join('\n')
        if (data === '[DONE]') return { __done: true }
        let parsed: Wire
        try {
          parsed = JSON.parse(data) as Wire
        } catch {
          throw new ProviderUnavailableError('Mistral sent malformed streaming JSON')
        }
        if (parsed['error']) {
          const error = parsed['error'] as Wire
          throw new ProviderError(`Mistral stream error: ${String(error['message'] ?? 'provider error')}`)
        }
        return parsed
      }
      try {
        let complete = false
        while (!complete) {
          const { value, done } = await reader.read()
          buffer += decoder.decode(value, { stream: !done })
          let newline = buffer.indexOf('\n')
          while (newline >= 0) {
            const line = buffer.slice(0, newline).replace(/\r$/, '')
            buffer = buffer.slice(newline + 1)
            if (line === '') {
              const event = dispatch(dataLines)
              dataLines = []
              if (event?.['__done'] === true) return
              const choices = event?.['choices'] as Wire[] | undefined
              const delta = choices?.[0]?.['delta'] as Wire | undefined
              const content = delta?.['content']
              if (typeof content === 'string' && content.length > 0) yield content
            } else if (line.startsWith('data:')) {
              dataLines.push(line.slice(5).replace(/^ /, ''))
            }
            newline = buffer.indexOf('\n')
          }
          if (done) {
            const event = dispatch(dataLines)
            if (event?.['__done'] === true) return
            const choices = event?.['choices'] as Wire[] | undefined
            const delta = choices?.[0]?.['delta'] as Wire | undefined
            const content = delta?.['content']
            if (typeof content === 'string' && content.length > 0) yield content
            complete = true
          }
        }
      } finally {
        await reader.cancel().catch(() => undefined)
      }
    } catch (error) {
      if (signal?.aborted) throw new ProviderCancelledError(dispatched)
      if (error instanceof ProviderError) throw error
      if (timedOut) throw new ProviderUnavailableError('Mistral request timed out')
      throw new ProviderUnavailableError(`Mistral stream network error: ${error instanceof Error ? error.message : String(error)}`)
    } finally {
      clearTimeout(timer)
      signal?.removeEventListener('abort', abortFromCaller)
    }
  }

  async healthCheck(): Promise<boolean> {
    try { this.headers(); return true } catch { return false }
  }
}

export function mistralAdapter(options: MistralAdapterOptions = {}): MistralAdapter {
  return new MistralAdapter(options)
}
