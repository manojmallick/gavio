/** ProviderAdapter interface and shared response-building helpers. */

import { PricingProvider, estimateTokens } from '../pricing.js'
import { ConfigurationError, ProviderError } from '../errors.js'
import type { UsageBreakdown } from '../pricing.js'
import { GavioRequest } from '../request.js'
import { GavioResponse } from '../response.js'
import type { ProviderCompletion } from '../tool-calling.js'
import { TokenUsage } from '../types.js'
import type { EndpointRegion } from '../residency.js'

/** Adapter to one LLM provider. */
export interface ProviderAdapter {
  readonly providerName: string
  /** Must be true before Gavio passes opaque request PDFs to this adapter. */
  readonly supportsPdfs?: boolean
  /** Regions this adapter's endpoint may process in; absent means unknown. */
  readonly endpointRegions?: readonly EndpointRegion[]
  /** Request-specific routing regions for adapters with model-dependent routing. */
  endpointRegionsFor?(request: GavioRequest): readonly EndpointRegion[]
  complete(request: GavioRequest): Promise<GavioResponse>
  stream?(request: GavioRequest): AsyncIterable<string>
  /** Build a response from a fully buffered stream (F-REL-06). */
  buildStreamResponse?(request: GavioRequest, content: string, startedAt: number): GavioResponse
  /** Embed the request's message contents (F-SEC-10). Optional per adapter. */
  embed?(request: GavioRequest): Promise<GavioResponse>
  healthCheck(): Promise<boolean>
  readonly reportedModelVersion?: string | null
}

/** Base class with a shared pricing provider and response builder. */
export abstract class BaseProviderAdapter implements ProviderAdapter {
  protected readonly pricing: PricingProvider
  readonly supportsPdfs: boolean = false
  readonly endpointRegions: readonly EndpointRegion[] = []

  constructor(pricing?: PricingProvider) {
    this.pricing = pricing ?? new PricingProvider()
  }

  abstract get providerName(): string
  abstract complete(request: GavioRequest): Promise<GavioResponse>
  async *stream(_request: GavioRequest): AsyncIterable<string> {
    throw new ProviderError(`${this.providerName} does not support streaming`)
  }
  async embed(_request: GavioRequest): Promise<GavioResponse> {
    throw new ProviderError(`${this.providerName} does not support embeddings`)
  }
  abstract healthCheck(): Promise<boolean>

  get reportedModelVersion(): string | null {
    return null
  }

  /**
   * Build a response from a fully buffered stream (F-REL-06). Streamed chunks
   * carry text only, so token usage is estimated from prompt + content.
   */
  buildStreamResponse(request: GavioRequest, content: string, startedAt: number): GavioResponse {
    const usage = new TokenUsage(
      estimateTokens(request.promptText()),
      estimateTokens(content),
    )
    return this.buildResponse(
      request,
      content,
      usage,
      this.reportedModelVersion ?? request.model,
      startedAt,
      undefined,
      'chat',
      'estimated-from-text',
    )
  }

  /** Build an embedding response — empty content, one vector per input (F-SEC-10). */
  protected buildEmbedResponse(
    request: GavioRequest,
    vectors: number[][],
    usage: TokenUsage,
    modelVersion: string,
    startedAt: number,
    usageBasis = 'provider-reported',
  ): GavioResponse {
    const response = this.buildResponse(
      request, '', usage, modelVersion, startedAt, undefined, 'embedding', usageBasis,
    )
    response.embeddings = vectors
    return response
  }

  /** Build a response from a parsed provider completion, tool calls included (F-ADP-03). */
  protected buildCompletionResponse(
    request: GavioRequest,
    completion: ProviderCompletion,
    startedAt: number,
  ): GavioResponse {
    const response = this.buildResponse(
      request,
      completion.content,
      completion.usage,
      completion.modelVersion ?? request.model,
      startedAt,
      completion.usageBreakdown ?? undefined,
      'chat',
      completion.usageBasis,
    )
    response.toolCalls = [...completion.toolCalls]
    response.finishReason = completion.finishReason
    if (completion.providerRequestId) response.metadata['providerRequestId'] = completion.providerRequestId
    if (completion.providerStatusCode !== null) response.metadata['providerStatusCode'] = completion.providerStatusCode
    return response
  }

  protected buildResponse(
    request: GavioRequest,
    content: string,
    usage: TokenUsage,
    modelVersion: string,
    startedAt: number,
    usageBreakdown?: UsageBreakdown,
    operation = 'chat',
    usageBasis = 'provider-reported',
  ): GavioResponse {
    const latencyMs = Math.floor(performance.now() - startedAt)
    const assessment = this.pricing.assess(
      modelVersion || request.model,
      usageBreakdown ?? usage,
      { provider: this.providerName, operation, requestedModel: request.model },
    )
    const costUsd = assessment.amountUsd !== null && assessment.currency === 'USD'
      ? Number(assessment.amountUsd)
      : this.pricing.estimate(request.model, usage)
    const costAssessment: Record<string, unknown> = { ...assessment }
    if (usageBasis === 'unknown') {
      costAssessment['status'] = 'unknown'
      costAssessment['amount'] = null
      costAssessment['amountUsd'] = null
      costAssessment['reason'] = 'provider-usage-unavailable'
    } else if (usageBasis === 'estimated-from-text' && assessment.status !== 'free') {
      costAssessment['estimatedAmount'] = assessment.amount
      costAssessment['status'] = 'unknown'
      costAssessment['amount'] = null
      costAssessment['amountUsd'] = null
      costAssessment['reason'] = 'final-provider-usage-unavailable'
    }
    return new GavioResponse({
      traceId: request.traceId,
      content,
      model: request.model,
      provider: this.providerName,
      modelVersion: modelVersion || request.model,
      usage,
      costUsd,
      latencyMs,
      metadata: { gavioCostAssessment: costAssessment, usageBasis },
    })
  }
}

/** Fail before dispatch when an adapter has not declared PDF wire support. */
export function assertPdfSupport(adapter: ProviderAdapter, request: GavioRequest): void {
  if (request.pdfs.length > 0 && adapter.supportsPdfs !== true) {
    throw new ConfigurationError(
      `${adapter.providerName} does not declare PDF support; provide an adapter with supportsPdfs=true`,
    )
  }
}
