/**
 * discoveryEngineAdapter — Google Cloud Discovery Engine / Vertex AI Search.
 *
 * Supports both Grounded Conversational Answer (`:answer`, default) and
 * Enterprise Search (`:search`), carrying citations and source references into
 * `GavioResponse.metadata.grounding` while keeping `toProviderPayload` /
 * `fromProviderResponse` pure for unit and vector testing.
 */

import { ConfigurationError } from '../errors.js'
import { estimateTokens } from '../pricing.js'
import type { PricingProvider } from '../pricing.js'
import type { GavioRequest } from '../request.js'
import type { GavioResponse } from '../response.js'
import { ProviderCompletion } from '../tool-calling.js'
import type { Wire } from '../tool-calling.js'
import { FinishReason, TokenUsage, type Message } from '../types.js'
import { BaseProviderAdapter } from './base.js'
import { postJson } from './http.js'

const DEFAULT_BASE_URL = 'https://discoveryengine.googleapis.com'

export type DiscoveryEngineMode = 'answer' | 'search'

export interface DiscoveryEnginePayloadOptions {
  mode?: DiscoveryEngineMode
  includeCitations?: boolean
  ignoreAdversarialQuery?: boolean
  pageSize?: number
}

export interface DiscoveryEngineGroundingMetadata {
  mode: DiscoveryEngineMode
  state: string | null
  citationCount: number
  referenceCount: number
  references: Array<{
    document: string | null
    title: string | null
    uri: string | null
  }>
}

export interface DiscoveryEngineAdapterOptions {
  projectId?: string
  engineId?: string
  location?: string
  collection?: string
  servingConfig?: string
  mode?: DiscoveryEngineMode
  accessToken?: string
  tokenProvider?: () => string | Promise<string>
  baseUrl?: string
  timeoutMs?: number
  includeCitations?: boolean
  ignoreAdversarialQuery?: boolean
  pageSize?: number
  pricing?: PricingProvider
}

function extractPromptParts(messages: Message[]): { query: string; preamble: string | null } {
  const systems: string[] = []
  let lastUser = ''
  for (const msg of messages) {
    const text = msg.content || ''
    if (msg.role === 'system') {
      if (text) systems.push(text)
    } else if (msg.role === 'user') {
      lastUser = text
    }
  }
  const fallback = messages.map((m) => m.content || '').filter(Boolean).join('\n')
  return {
    query: lastUser || fallback,
    preamble: systems.length > 0 ? systems.join('\n') : null,
  }
}

/** Build a Discovery Engine `:answer` or `:search` request body from `request`. */
export function toProviderPayload(
  request: GavioRequest,
  options: DiscoveryEnginePayloadOptions = {},
): Wire {
  const mode: DiscoveryEngineMode = options.mode ?? 'answer'
  const includeCitations = options.includeCitations ?? true
  const ignoreAdversarialQuery = options.ignoreAdversarialQuery ?? true
  const { query, preamble } = extractPromptParts(request.messages)

  if (mode === 'search') {
    return {
      query,
      pageSize: options.pageSize ?? 5,
      contentSearchSpec: {
        snippetSpec: { returnSnippet: true },
        summarySpec: {
          summaryResultCount: options.pageSize ?? 5,
          includeCitations,
          ignoreAdversarialQuery,
        },
      },
    }
  }

  const answerGenerationSpec: Wire = {
    includeCitations,
    ignoreAdversarialQuery,
  }
  if (preamble) {
    answerGenerationSpec['promptSpec'] = { preamble }
  }
  return {
    query: { text: query },
    answerGenerationSpec,
  }
}

/** Extract grounding citations & source document references from a raw Discovery Engine payload. */
export function extractGroundingMetadata(payload: Wire): DiscoveryEngineGroundingMetadata {
  const answer: Wire | undefined = payload['answer'] as Wire | undefined
  if (answer) {
    const rawRefs: Wire[] = Array.isArray(answer['references']) ? answer['references'] : []
    const references = rawRefs.map((ref) => {
      const chunk = (ref['chunkInfo'] ?? {}) as Wire
      const docMeta = (chunk['documentMetadata'] ?? {}) as Wire
      const struct = (ref['structuredDocumentInfo'] ?? {}) as Wire
      const structData = (struct['structData'] ?? {}) as Wire
      return {
        document: (docMeta['document'] ?? struct['document'] ?? null) as string | null,
        title: (docMeta['title'] ?? structData['title'] ?? struct['title'] ?? null) as
          | string
          | null,
        uri: (docMeta['uri'] ?? structData['uri'] ?? struct['uri'] ?? null) as string | null,
      }
    })
    const citations: Wire[] = Array.isArray(answer['citations']) ? answer['citations'] : []
    return {
      mode: 'answer',
      state: (answer['state'] ?? null) as string | null,
      citationCount: citations.length,
      referenceCount: references.length,
      references,
    }
  }

  const results: Wire[] = Array.isArray(payload['results']) ? payload['results'] : []
  const summary: Wire = (payload['summary'] ?? {}) as Wire
  const withMeta = (summary['summaryWithMetadata'] ?? {}) as Wire
  const citeMeta = (withMeta['citationMetadata'] ?? {}) as Wire
  const citations: Wire[] = Array.isArray(citeMeta['citations']) ? citeMeta['citations'] : []
  const references = results.map((item) => {
    const doc = (item['document'] ?? {}) as Wire
    const struct = (doc['structData'] ?? {}) as Wire
    const derived = (doc['derivedStructData'] ?? {}) as Wire
    return {
      document: (doc['name'] ?? doc['id'] ?? null) as string | null,
      title: (struct['title'] ?? derived['title'] ?? null) as string | null,
      uri: (struct['uri'] ?? derived['uri'] ?? derived['link'] ?? null) as string | null,
    }
  })

  return {
    mode: 'search',
    state: null,
    citationCount: citations.length,
    referenceCount: references.length,
    references,
  }
}

/** Parse a Discovery Engine `:answer` or `:search` payload into a Gavio completion. */
export function fromProviderResponse(payload: Wire, promptText = ''): ProviderCompletion {
  const answer: Wire | undefined = payload['answer'] as Wire | undefined
  const summary: Wire | undefined = payload['summary'] as Wire | undefined
  const content = String(
    answer?.['answerText'] ?? summary?.['summaryText'] ?? '',
  )
  return new ProviderCompletion({
    content,
    toolCalls: [],
    finishReason: FinishReason.STOP,
    usage: new TokenUsage(estimateTokens(promptText), estimateTokens(content)),
    usageBasis: 'estimated-from-text',
    providerRequestId: payload['__gavioProviderRequestId'] as string | undefined,
    providerStatusCode: payload['__gavioProviderStatusCode'] as number | undefined,
  })
}

class DiscoveryEngineAdapter extends BaseProviderAdapter {
  private readonly projectId: string | undefined
  private readonly engineId: string | undefined
  private readonly location: string
  private readonly collection: string
  private readonly servingConfig: string
  private readonly mode: DiscoveryEngineMode
  private readonly accessToken: string | undefined
  private readonly tokenProvider: (() => string | Promise<string>) | undefined
  private readonly baseUrl: string
  private readonly timeoutSeconds: number
  private readonly includeCitations: boolean
  private readonly ignoreAdversarialQuery: boolean
  private readonly pageSize: number

  constructor(options: DiscoveryEngineAdapterOptions = {}) {
    super(options.pricing)
    this.projectId =
      options.projectId ??
      process.env['DISCOVERY_ENGINE_PROJECT_ID'] ??
      process.env['GOOGLE_CLOUD_PROJECT']
    this.engineId = options.engineId ?? process.env['DISCOVERY_ENGINE_ENGINE_ID']
    this.location = options.location ?? 'global'
    this.collection = options.collection ?? 'default_collection'
    this.servingConfig = options.servingConfig ?? 'default_search'
    this.mode = options.mode ?? 'answer'
    this.accessToken =
      options.accessToken ??
      process.env['DISCOVERY_ENGINE_ACCESS_TOKEN'] ??
      process.env['GOOGLE_OAUTH_ACCESS_TOKEN']
    this.tokenProvider = options.tokenProvider
    this.baseUrl = (options.baseUrl ?? DEFAULT_BASE_URL).replace(/\/+$/, '')
    this.timeoutSeconds = (options.timeoutMs ?? 30_000) / 1000
    this.includeCitations = options.includeCitations ?? true
    this.ignoreAdversarialQuery = options.ignoreAdversarialQuery ?? true
    this.pageSize = options.pageSize ?? 5
  }

  get providerName(): string {
    return 'discovery_engine'
  }

  url(mode: DiscoveryEngineMode = this.mode): string {
    return (
      `${this.baseUrl}/v1/projects/${this.projectId}/locations/${this.location}` +
      `/collections/${this.collection}/engines/${this.engineId}` +
      `/servingConfigs/${this.servingConfig}:${mode}`
    )
  }

  headers(token: string): Record<string, string> {
    const out: Record<string, string> = { Authorization: `Bearer ${token}` }
    if (this.projectId) out['X-Goog-User-Project'] = this.projectId
    return out
  }

  private async resolveToken(): Promise<string> {
    if (this.tokenProvider) return await this.tokenProvider()
    if (this.accessToken) return this.accessToken
    throw new ConfigurationError(
      'DiscoveryEngineAdapter requires accessToken, tokenProvider, or DISCOVERY_ENGINE_ACCESS_TOKEN',
    )
  }

  async complete(request: GavioRequest): Promise<GavioResponse> {
    if (!this.projectId || !this.engineId) {
      throw new ConfigurationError(
        'DiscoveryEngineAdapter requires projectId and engineId',
      )
    }
    const token = await this.resolveToken()
    const payload = toProviderPayload(request, {
      mode: this.mode,
      includeCitations: this.includeCitations,
      ignoreAdversarialQuery: this.ignoreAdversarialQuery,
      pageSize: this.pageSize,
    })
    const started = performance.now()
    const data = await postJson(
      this.url(this.mode),
      payload,
      this.headers(token),
      this.timeoutSeconds,
      request.signal,
    )
    const response = this.buildCompletionResponse(
      request,
      fromProviderResponse(data, request.promptText()),
      started,
    )
    response.metadata['grounding'] = extractGroundingMetadata(data)
    return response
  }

  async healthCheck(): Promise<boolean> {
    return !!(this.projectId && this.engineId && (this.accessToken || this.tokenProvider))
  }
}

/** Factory: build a Google Cloud Discovery Engine / Vertex AI Search adapter. */
export function discoveryEngineAdapter(
  options: DiscoveryEngineAdapterOptions = {},
): DiscoveryEngineAdapter {
  return new DiscoveryEngineAdapter(options)
}
