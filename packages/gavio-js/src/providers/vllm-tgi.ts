/** OpenAI Chat Completions adapters for self-hosted vLLM and TGI servers. */

import {
  ConfigurationError,
  ProviderCancelledError,
  ProviderError,
  ProviderUnavailableError,
  RateLimitError,
  ServerError,
} from '../errors.js'
import type { PricingProvider } from '../pricing.js'
import { normalizeEndpointRegions } from '../residency.js'
import type { EndpointRegion } from '../residency.js'
import type { GavioRequest } from '../request.js'
import type { GavioResponse } from '../response.js'
import type { ProviderCompletion, Wire } from '../tool-calling.js'
import type { ProviderAdapter } from './base.js'
import { BaseProviderAdapter } from './base.js'
import { postJson } from './http.js'
import { providerRetryAfterMs } from './rate-limit-feedback.js'
import { fromProviderResponse as fromChatCompletion, toProviderPayload as toChatCompletion } from './openai.js'

export type SelfHostedEngine = 'vllm' | 'tgi'

export interface SelfHostedAdapterOptions {
  apiKey?: string
  /** Server root URL. A trailing `/v1` is accepted and removed. */
  baseUrl?: string
  timeoutMs?: number
  pricing?: PricingProvider
  /** Explicit operator-declared locations. Hostnames never imply geography. */
  endpointRegions?: readonly EndpointRegion[]
}

const DEFAULT_BASE_URLS: Record<SelfHostedEngine, string> = {
  vllm: 'http://localhost:8000',
  tgi: 'http://localhost:8080',
}

/** Build the OpenAI Chat Completions request shared by vLLM and TGI. */
export function toProviderPayload(request: GavioRequest): Wire {
  return toChatCompletion(request)
}

/** Parse an OpenAI Chat Completions response into normalized parts. */
export function fromProviderResponse(payload: Wire): ProviderCompletion {
  return fromChatCompletion(payload)
}

function normalizeBaseUrl(value: string, engine: SelfHostedEngine): string {
  if (!value.trim()) throw new ConfigurationError(`${engine} baseUrl must not be empty`)
  let parsed: URL
  try {
    parsed = new URL(value.trim())
  } catch {
    throw new ConfigurationError(`${engine} baseUrl must be an http(s) URL`)
  }
  if (
    (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') ||
    !parsed.hostname || parsed.username || parsed.password || parsed.search || parsed.hash
  ) {
    throw new ConfigurationError(
      `${engine} baseUrl must be an http(s) URL without user info, query, or fragment`,
    )
  }
  if (parsed.pathname.replace(/\/+$/, '').endsWith('/v1')) {
    parsed.pathname = parsed.pathname.replace(/\/v1\/?$/, '')
  }
  return parsed.toString().replace(/\/$/, '')
}

function responseRequestId(headers: Headers): string | undefined {
  for (const name of ['x-request-id', 'request-id']) {
    const value = headers.get(name)?.trim()
    if (value) return value.slice(0, 512)
  }
  return undefined
}

class SelfHostedAdapter extends BaseProviderAdapter {
  private readonly engine: SelfHostedEngine
  private readonly apiKey: string | undefined
  private readonly baseUrl: string
  private readonly timeoutSeconds: number
  readonly endpointRegions: readonly EndpointRegion[]

  constructor(engine: SelfHostedEngine, options: SelfHostedAdapterOptions = {}) {
    super(options.pricing)
    this.engine = engine
    const envPrefix = engine.toUpperCase()
    this.apiKey = options.apiKey ?? process.env[`${envPrefix}_API_KEY`]
    const configuredUrl = options.baseUrl ?? process.env[`${envPrefix}_BASE_URL`] ?? DEFAULT_BASE_URLS[engine]
    this.baseUrl = normalizeBaseUrl(configuredUrl, engine)
    this.endpointRegions = normalizeEndpointRegions(options.endpointRegions ?? [])
    const timeoutMs = options.timeoutMs ?? 30_000
    if (!Number.isFinite(timeoutMs) || timeoutMs <= 0) {
      throw new ConfigurationError('timeoutMs must be a positive finite number')
    }
    this.timeoutSeconds = timeoutMs / 1000
  }

  get providerName(): string {
    return this.engine
  }

  private headers(): Record<string, string> {
    return this.apiKey ? { Authorization: `Bearer ${this.apiKey}` } : {}
  }

  private chatUrl(): string {
    return `${this.baseUrl}/v1/chat/completions`
  }

  private healthUrl(): string {
    return `${this.baseUrl}/health`
  }

  async complete(request: GavioRequest): Promise<GavioResponse> {
    const started = performance.now()
    const response = await postJson(
      this.chatUrl(),
      toProviderPayload(request),
      this.headers(),
      this.timeoutSeconds,
      request.signal,
    )
    return this.buildCompletionResponse(request, fromProviderResponse(response), started)
  }

  async *stream(request: GavioRequest): AsyncIterable<string> {
    if ((request.tools?.length ?? 0) > 0) {
      throw new ConfigurationError(
        'stream() does not support tools yet (streaming tool-call deltas are not implemented); use complete()',
      )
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
      const response = await fetch(this.chatUrl(), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...this.headers(), Accept: 'text/event-stream' },
        body: JSON.stringify(payload),
        signal: controller.signal,
      })
      if (!response.ok) {
        const detail = (await response.text().catch(() => '')).slice(0, 200)
        const requestId = responseRequestId(response.headers)
        if (response.status === 429) {
          throw new RateLimitError(`429 from ${this.engine}: ${detail}`, {
            statusCode: response.status,
            providerRequestId: requestId,
            retryAfterMs: providerRetryAfterMs(response.headers),
          })
        }
        if (response.status >= 500) {
          throw new ServerError(`${response.status} from ${this.engine}: ${detail}`, {
            statusCode: response.status,
            providerRequestId: requestId,
          })
        }
        throw new ProviderUnavailableError(`${response.status} from ${this.engine}: ${detail}`, {
          statusCode: response.status,
          providerRequestId: requestId,
        })
      }
      if (!response.body) {
        throw new ProviderUnavailableError(`${this.engine} streaming response has no body`)
      }
      const reader = response.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      let dataLines: string[] = []
      const dispatch = (lines: string[]): Wire | null => {
        if (lines.length === 0) return null
        const data = lines.join('\n')
        if (data === '[DONE]') return { __done: true }
        let event: Wire
        try {
          event = JSON.parse(data) as Wire
        } catch {
          throw new ProviderUnavailableError(`${this.engine} sent malformed streaming JSON`)
        }
        if (event['error']) {
          const detail = (event['error'] as Wire)['message'] ?? 'provider error'
          throw new ProviderError(`${this.engine} stream error: ${String(detail)}`)
        }
        return event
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
              if (typeof content === 'string' && content) yield content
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
            if (typeof content === 'string' && content) yield content
            complete = true
          }
        }
      } finally {
        await reader.cancel().catch(() => undefined)
      }
    } catch (error) {
      if (signal?.aborted) throw new ProviderCancelledError(dispatched)
      if (error instanceof ProviderError) throw error
      if (timedOut) throw new ProviderUnavailableError(`${this.engine} request timed out`)
      throw new ProviderUnavailableError(
        `${this.engine} stream network error: ${error instanceof Error ? error.message : String(error)}`,
      )
    } finally {
      clearTimeout(timer)
      signal?.removeEventListener('abort', abortFromCaller)
    }
  }

  async healthCheck(): Promise<boolean> {
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), this.timeoutSeconds * 1000)
    try {
      const response = await fetch(this.healthUrl(), {
        method: 'GET',
        headers: this.headers(),
        signal: controller.signal,
      })
      return response.ok
    } catch {
      return false
    } finally {
      clearTimeout(timer)
    }
  }
}

export function vllmAdapter(options: SelfHostedAdapterOptions = {}): ProviderAdapter {
  return new SelfHostedAdapter('vllm', options)
}

export function tgiAdapter(options: SelfHostedAdapterOptions = {}): ProviderAdapter {
  return new SelfHostedAdapter('tgi', options)
}
