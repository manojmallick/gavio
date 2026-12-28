/** Deterministic capability, residency and estimated-cost routing. */

import {
  ProviderError,
  ProviderUnavailableError,
  RateLimitError,
  ServerError,
  TimeoutError,
  ConfigurationError,
} from '../../errors.js'
import type { InterceptorContext } from '../../context.js'
import type { ProviderAdapter } from '../../providers/base.js'
import type { GavioRequest } from '../../request.js'
import { evaluateResidency } from '../../residency.js'
import type { GavioResponse } from '../../response.js'
import { coerceProvider } from '../../types.js'
import type { Executor, ExecutorPolicy } from '../base.js'

export const ACTIVE_ADAPTER_KEY = 'gavio:active-provider-adapter'
export const ROUTING_DECISION_KEY = 'gavio:routing-decision'
const UTF8_ENCODER = new TextEncoder()

function compareRouteIds(left: string, right: string): number {
  const leftBytes = UTF8_ENCODER.encode(left)
  const rightBytes = UTF8_ENCODER.encode(right)
  const sharedLength = Math.min(leftBytes.length, rightBytes.length)
  for (let index = 0; index < sharedLength; index++) {
    if (leftBytes[index] !== rightBytes[index]) return leftBytes[index]! - rightBytes[index]!
  }
  return leftBytes.length - rightBytes.length
}

export interface RouteCandidate {
  routeId: string
  adapter: ProviderAdapter
  model: string
  capabilities?: readonly string[]
  weight?: number
  priority?: number
  /** Caller-supplied estimate only. It does not reserve or establish billed cost. */
  estimatedCostUsd?: number
}

export interface PolicyRouterOptions {
  candidates: RouteCandidate[]
  requiredCapabilities?: readonly string[]
  maxEstimatedCostUsd?: number
  seed?: string
  maxAttemptsPerRoute?: number
  circuitFailureThreshold?: number
  circuitResetAfterMs?: number
}

interface NormalizedCandidate extends RouteCandidate {
  capabilities: readonly string[]
  weight: number
  priority: number
}

interface Circuit {
  failures: number
  openedAt: number | null
}

export function fnv1a32(value: string): number {
  let hash = 0x811c9dc5
  for (const byte of new TextEncoder().encode(value)) hash = Math.imul(hash ^ byte, 0x01000193) >>> 0
  return hash >>> 0
}

export function weightedRouteIndex(
  seed: string,
  requestKey: string,
  candidates: readonly Pick<RouteCandidate, 'routeId' | 'weight'>[],
): { hash: number; bucket: number; index: number } {
  const sorted = [...candidates].sort((a, b) => compareRouteIds(a.routeId, b.routeId))
  const total = sorted.reduce((sum, candidate) => sum + (candidate.weight ?? 1), 0)
  if (sorted.length === 0 || !Number.isSafeInteger(total) || total < 1) {
    throw new TypeError('weighted route selection requires at least one candidate')
  }
  const hash = fnv1a32(`${seed}\0${requestKey}`)
  const bucket = hash % total
  let offset = 0
  for (let index = 0; index < sorted.length; index++) {
    offset += sorted[index]!.weight ?? 1
    if (bucket < offset) return { hash, bucket, index }
  }
  throw new Error('weighted route bucket fell outside the candidate weights')
}

class PolicyRouter implements ExecutorPolicy {
  readonly name = 'policy_router'
  readonly isExecutorPolicy = true as const
  readonly dryRunSafe = true

  private readonly candidates: readonly NormalizedCandidate[]
  private readonly requiredCapabilities: ReadonlySet<string>
  private readonly maxEstimatedCostUsd: number | undefined
  private readonly seed: string
  private readonly maxAttemptsPerRoute: number
  private readonly circuitFailureThreshold: number
  private readonly circuitResetAfterMs: number
  private readonly circuits = new Map<string, Circuit>()

  constructor(options: PolicyRouterOptions) {
    if (!options.candidates?.length) throw new TypeError('policyRouter requires at least one route candidate')
    const ids = options.candidates.map((candidate) => candidate.routeId)
    if (ids.some((id) => !id?.trim()) || new Set(ids).size !== ids.length) {
      throw new TypeError('routeId values must be non-empty and unique')
    }
    this.candidates = options.candidates.map((candidate) => {
      const weight = candidate.weight ?? 1
      if (!candidate.model?.trim()) throw new TypeError('route model must be a non-empty string')
      if (!Number.isSafeInteger(weight) || weight < 1) throw new TypeError('route weight must be a positive integer')
      if (candidate.estimatedCostUsd !== undefined && (!Number.isFinite(candidate.estimatedCostUsd) || candidate.estimatedCostUsd < 0)) {
        throw new TypeError('estimatedCostUsd must be a finite non-negative number')
      }
      return { ...candidate, capabilities: [...(candidate.capabilities ?? [])], weight, priority: candidate.priority ?? 100 }
    })
    if (options.maxEstimatedCostUsd !== undefined && (!Number.isFinite(options.maxEstimatedCostUsd) || options.maxEstimatedCostUsd < 0)) {
      throw new TypeError('maxEstimatedCostUsd must be a finite non-negative number')
    }
    this.maxEstimatedCostUsd = options.maxEstimatedCostUsd
    this.requiredCapabilities = new Set(options.requiredCapabilities ?? [])
    this.seed = options.seed ?? 'gavio-route-v1'
    this.maxAttemptsPerRoute = options.maxAttemptsPerRoute ?? 1
    this.circuitFailureThreshold = options.circuitFailureThreshold ?? 3
    this.circuitResetAfterMs = options.circuitResetAfterMs ?? 30_000
    if (!Number.isSafeInteger(this.maxAttemptsPerRoute) || this.maxAttemptsPerRoute < 1) {
      throw new TypeError('maxAttemptsPerRoute must be >= 1')
    }
    if (!Number.isSafeInteger(this.circuitFailureThreshold) || this.circuitFailureThreshold < 1) {
      throw new TypeError('circuitFailureThreshold must be >= 1')
    }
    if (!Number.isSafeInteger(this.circuitResetAfterMs) || this.circuitResetAfterMs < 1) {
      throw new TypeError('circuitResetAfterMs must be >= 1')
    }
  }

  async around(request: GavioRequest, ctx: InterceptorContext, callNext: Executor): Promise<GavioResponse> {
    ctx.markFired(this.name)
    if (request.metadata['call_type'] === 'embedding' || request.metadata['call_type'] === 'stream') {
      return callNext(request)
    }

    const required = new Set(this.requiredCapabilities)
    if ((request.tools?.length ?? 0) > 0) required.add('tools')
    const eligible: NormalizedCandidate[] = []
    const excluded: Array<{ routeId: string; reason: string }> = []
    for (const candidate of this.candidates) {
      const missing = [...required].filter((capability) => !candidate.capabilities.includes(capability)).sort()
      if (missing.length) {
        excluded.push({ routeId: candidate.routeId, reason: `missing_capability:${missing.join(',')}` })
        continue
      }
      const residency = evaluateResidency(
        request.residency,
        candidate.adapter.endpointRegionsFor?.(request) ?? candidate.adapter.endpointRegions ?? [],
      )
      if (residency !== null && !residency.allowed) {
        excluded.push({ routeId: candidate.routeId, reason: 'residency' })
        continue
      }
      if (this.maxEstimatedCostUsd !== undefined) {
        if (candidate.estimatedCostUsd === undefined) {
          excluded.push({ routeId: candidate.routeId, reason: 'estimated_cost_unknown' })
          continue
        }
        if (candidate.estimatedCostUsd > this.maxEstimatedCostUsd) {
          excluded.push({ routeId: candidate.routeId, reason: 'estimated_cost_over_limit' })
          continue
        }
      }
      if (this.circuitIsOpen(candidate.routeId)) {
        excluded.push({ routeId: candidate.routeId, reason: 'circuit_open' })
        continue
      }
      eligible.push(candidate)
    }

    if (!eligible.length) {
      ctx.inspect('routing', { status: 'no_eligible_route', excludedRoutes: excluded })
      throw new ConfigurationError('policyRouter has no route satisfying capability, residency, budget, and circuit constraints')
    }

    const configuredKey = request.metadata['routingKey']
    const requestKey = typeof configuredKey === 'string' && configuredKey.trim() !== ''
      ? configuredKey.trim()
      : request.traceId
    const selected = weightedRouteIndex(this.seed, requestKey, eligible)
    const sorted = [...eligible].sort((a, b) => compareRouteIds(a.routeId, b.routeId))
    const primary = sorted[selected.index]!
    const fallbackOrder = [primary, ...eligible
      .filter((candidate) => candidate.routeId !== primary.routeId)
      .sort((a, b) => a.priority - b.priority || compareRouteIds(a.routeId, b.routeId))]
    const decision: Record<string, unknown> & { attempts: Array<{ routeId: string; attempt: number }> } = {
      status: 'selected',
      algorithm: 'fnv1a32-weighted-v1',
      selectedRoute: primary.routeId,
      selectedProvider: primary.adapter.providerName,
      selectedModel: primary.model,
      selectionReason: 'weighted_hash_bucket',
      requestKeyHash: selected.hash.toString(16).padStart(8, '0'),
      bucket: selected.bucket,
      totalWeight: eligible.reduce((sum, candidate) => sum + candidate.weight, 0),
      eligibleRoutes: sorted.map((candidate) => candidate.routeId),
      excludedRoutes: excluded,
      fallbackOrder: fallbackOrder.map((candidate) => candidate.routeId),
      attempts: [],
    }
    ctx.state[ROUTING_DECISION_KEY] = decision
    ctx.inspect('routing', decision)

    let lastError: unknown
    for (let candidateIndex = 0; candidateIndex < fallbackOrder.length; candidateIndex++) {
      const candidate = fallbackOrder[candidateIndex]!
      for (let attempt = 1; attempt <= this.maxAttemptsPerRoute; attempt++) {
        const rerouted = request.copyWithMessages(request.messages)
        rerouted.provider = coerceProvider(candidate.adapter.providerName)
        rerouted.model = candidate.model
        ctx.state[ACTIVE_ADAPTER_KEY] = candidate.adapter
        ctx.state['gavio:routing-route'] = candidate.routeId
        decision.attempts.push({ routeId: candidate.routeId, attempt })
        try {
          const response = await callNext(rerouted)
          this.recordSuccess(candidate.routeId)
          return response
        } catch (error) {
          if (!isRetryable(error)) throw error
          lastError = error
          this.recordFailure(candidate.routeId)
          const retryingSameRoute = attempt < this.maxAttemptsPerRoute && !this.circuitIsOpen(candidate.routeId)
          const retryingFallback = !retryingSameRoute && fallbackOrder
            .slice(candidateIndex + 1)
            .some((nextCandidate) => !this.circuitIsOpen(nextCandidate.routeId))
          const retrying = retryingSameRoute || retryingFallback
          if (retrying) ctx.retryCount += 1
          ctx.recordRetryCause({
            attempt,
            errorType: error instanceof Error ? error.name : typeof error,
            retrying,
            routeId: candidate.routeId,
          })
          if (!retryingSameRoute) break
        }
      }
    }
    throw lastError
  }

  private circuitIsOpen(routeId: string): boolean {
    const circuit = this.circuits.get(routeId)
    if (!circuit || circuit.openedAt === null) return false
    if (Date.now() - circuit.openedAt >= this.circuitResetAfterMs) {
      this.circuits.set(routeId, { failures: 0, openedAt: null })
      return false
    }
    return true
  }

  private recordFailure(routeId: string): void {
    const circuit = this.circuits.get(routeId) ?? { failures: 0, openedAt: null }
    circuit.failures += 1
    if (circuit.failures >= this.circuitFailureThreshold) circuit.openedAt = Date.now()
    this.circuits.set(routeId, circuit)
  }

  private recordSuccess(routeId: string): void {
    this.circuits.set(routeId, { failures: 0, openedAt: null })
  }
}

function isRetryable(error: unknown): boolean {
  if (error instanceof TimeoutError || error instanceof RateLimitError || error instanceof ServerError || error instanceof ProviderUnavailableError) {
    return true
  }
  if (!(error instanceof ProviderError)) return false
  return error.statusCode === 429 || (error.statusCode !== null && error.statusCode >= 500 && error.statusCode <= 599)
}

export function policyRouter(options: PolicyRouterOptions): ExecutorPolicy {
  return new PolicyRouter(options)
}
