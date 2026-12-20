/** Request-level residency matching and metadata-only decisions (F-RES-01). */

import type { InterceptorContext } from './context.js'
import { ConfigurationError, ResidencyPolicyBlockedError } from './errors.js'

export type ResidencyRequirement = 'eu' | readonly string[]

export interface EndpointRegion {
  id: string
  jurisdiction: string
}

export interface ResidencyDecision {
  requestedResidency: ResidencyRequirement
  endpointRegions: EndpointRegion[]
  allowed: boolean
}

export function normalizeResidency(
  value: ResidencyRequirement | null | undefined,
): ResidencyRequirement | null {
  if (value === undefined || value === null) return null
  if (typeof value === 'string') {
    const normalized = value.trim().toLowerCase()
    if (normalized !== 'eu') {
      throw new ConfigurationError("residency string must be 'eu'; use a region list otherwise")
    }
    return 'eu'
  }
  if (!Array.isArray(value)) {
    throw new ConfigurationError("residency must be 'eu' or a list of region ids")
  }
  const regions = value.map((region) => {
    if (typeof region !== 'string' || !region.trim()) {
      throw new ConfigurationError('residency region list must contain non-empty strings')
    }
    return region.trim().toLowerCase()
  })
  if (regions.length === 0) {
    throw new ConfigurationError('residency region list must contain a non-empty region id')
  }
  if (new Set(regions).size !== regions.length) {
    throw new ConfigurationError('residency region list contains duplicate region ids')
  }
  return regions.sort()
}

export function normalizeEndpointRegions(values: readonly EndpointRegion[]): EndpointRegion[] {
  const regions = values.map((value) => {
    if (
      value === null ||
      typeof value !== 'object' ||
      typeof value.id !== 'string' ||
      typeof value.jurisdiction !== 'string' ||
      !value.id.trim() ||
      !value.jurisdiction.trim()
    ) {
      throw new ConfigurationError('endpoint regions require non-empty id and jurisdiction strings')
    }
    return { id: value.id.trim().toLowerCase(), jurisdiction: value.jurisdiction.trim().toLowerCase() }
  })
  if (new Set(regions.map((region) => region.id)).size !== regions.length) {
    throw new ConfigurationError('endpoint region ids must be unique')
  }
  return regions.sort((a, b) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0))
}

export function evaluateResidency(
  requested: ResidencyRequirement | null | undefined,
  endpointRegions: readonly EndpointRegion[],
): ResidencyDecision | null {
  const normalized = normalizeResidency(requested)
  if (normalized === null) return null
  const endpoints = normalizeEndpointRegions(endpointRegions)
  const allowed = endpoints.length > 0 && endpoints.every((region) =>
    normalized === 'eu'
      ? region.jurisdiction === 'eu'
      : normalized.includes(region.id) || normalized.includes(region.jurisdiction),
  )
  return { requestedResidency: normalized, endpointRegions: endpoints, allowed }
}

export function recordResidencyDecision(
  ctx: InterceptorContext,
  decision: ResidencyDecision,
): void {
  const event = {
    requestedResidency: decision.requestedResidency,
    endpointRegions: decision.endpointRegions.map((region) => ({ ...region })),
    outcome: decision.allowed ? 'allow' : ctx.dryRun ? 'would_block' : 'deny',
  }
  const events = (ctx.state['data_residency_events'] as Record<string, unknown>[] | undefined) ?? []
  events.push(event)
  ctx.state['data_residency_events'] = events
  ctx.inspect('data_residency', event)
  if (!decision.allowed) ctx.state['data_residency_blocked'] = true
}

export function enforceResidency(
  requested: ResidencyRequirement | null | undefined,
  endpointRegions: readonly EndpointRegion[],
  ctx: InterceptorContext,
): void {
  const decision = evaluateResidency(requested, endpointRegions)
  if (decision === null) return
  recordResidencyDecision(ctx, decision)
  if (!decision.allowed) {
    const reason = ctx.dryRun ? 'dry_run_would_block' : 'endpoint_region_not_allowed'
    throw new ResidencyPolicyBlockedError(decision.requestedResidency, decision.endpointRegions, reason)
  }
}
