/** Explicit endpoint-region declaration for provider adapters (F-RES-01). */

import { ConfigurationError } from '../errors.js'
import { normalizeEndpointRegions } from '../residency.js'
import type { EndpointRegion } from '../residency.js'
import type { GavioRequest } from '../request.js'
import type { GavioResponse } from '../response.js'
import type { ProviderAdapter } from './base.js'

/** Return a provider adapter wrapper with an explicit set of possible endpoints. */
export function withEndpointRegions(
  adapter: ProviderAdapter,
  endpointRegions: readonly EndpointRegion[],
): ProviderAdapter {
  const regions = normalizeEndpointRegions(endpointRegions)
  if (regions.length === 0) {
    throw new ConfigurationError('a region-aware adapter needs at least one endpoint region')
  }
  const wrapped: ProviderAdapter = {
    providerName: adapter.providerName,
    supportsPdfs: adapter.supportsPdfs,
    endpointRegions: regions,
    reportedModelVersion: adapter.reportedModelVersion,
    complete: (request: GavioRequest): Promise<GavioResponse> => adapter.complete(request),
    healthCheck: (): Promise<boolean> => adapter.healthCheck(),
  }
  if (adapter.endpointRegionsFor !== undefined) {
    wrapped.endpointRegionsFor = (request) => adapter.endpointRegionsFor!(request)
  }
  if (adapter.embed !== undefined) {
    wrapped.embed = (request) => adapter.embed!(request)
  }
  if (adapter.stream !== undefined) {
    wrapped.stream = (request) => adapter.stream!(request)
  }
  if (adapter.buildStreamResponse !== undefined) {
    wrapped.buildStreamResponse = (request, content, startedAt) =>
      adapter.buildStreamResponse!(request, content, startedAt)
  }
  return wrapped
}
