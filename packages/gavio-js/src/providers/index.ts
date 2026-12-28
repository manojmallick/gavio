/** Provider adapters and the provider registry. */

import { ConfigurationError } from '../errors.js'
import type { PricingProvider } from '../pricing.js'
import { Provider, coerceProvider } from '../types.js'
import { anthropicAdapter } from './anthropic.js'
import { azureOpenaiAdapter } from './azure-openai.js'
import { bedrockAdapter } from './bedrock.js'
import type { ProviderAdapter } from './base.js'
import { discoveryEngineAdapter } from './discovery-engine.js'
import { geminiAdapter } from './gemini.js'
import { mockProvider } from './mock.js'
import { mistralAdapter } from './mistral.js'
import { ollamaAdapter } from './ollama.js'
import { openaiAdapter } from './openai.js'
import { openrouterAdapter } from './openrouter.js'
import { tgiAdapter, vllmAdapter } from './vllm-tgi.js'

export type { ProviderAdapter } from './base.js'
export { BaseProviderAdapter } from './base.js'
export { withEndpointRegions } from './region-aware.js'
export type { EndpointRegion } from '../residency.js'
export { mockProvider } from './mock.js'
export type { MockProviderOptions } from './mock.js'
export { openaiAdapter } from './openai.js'
export type { OpenAIAdapterOptions } from './openai.js'
export { openrouterAdapter } from './openrouter.js'
export type { OpenRouterAdapterOptions } from './openrouter.js'
export { anthropicAdapter } from './anthropic.js'
export type { AnthropicAdapterOptions } from './anthropic.js'
export { geminiAdapter } from './gemini.js'
export type { GeminiAdapterOptions } from './gemini.js'
export { azureOpenaiAdapter } from './azure-openai.js'
export type { AzureOpenAIAdapterOptions } from './azure-openai.js'
export { bedrockAdapter } from './bedrock.js'
export type { BedrockAdapterOptions } from './bedrock.js'
export {
  fromProviderResponse as bedrockFromProviderResponse,
  toProviderPayload as bedrockToProviderPayload,
} from './bedrock.js'
export { discoveryEngineAdapter } from './discovery-engine.js'
export type {
  DiscoveryEngineAdapterOptions,
  DiscoveryEngineGroundingMetadata,
  DiscoveryEngineMode,
  DiscoveryEnginePayloadOptions,
} from './discovery-engine.js'
export { ollamaAdapter } from './ollama.js'
export type { OllamaAdapterOptions } from './ollama.js'
export { mistralAdapter } from './mistral.js'
export type { MistralAdapterOptions, MistralRegion } from './mistral.js'
export { tgiAdapter, vllmAdapter } from './vllm-tgi.js'
export type { SelfHostedAdapterOptions, SelfHostedEngine } from './vllm-tgi.js'
export {
  fromProviderResponse as tgiFromProviderResponse,
  toProviderPayload as tgiToProviderPayload,
} from './vllm-tgi.js'
export {
  fromProviderResponse as vllmFromProviderResponse,
  toProviderPayload as vllmToProviderPayload,
} from './vllm-tgi.js'
export {
  fromProviderResponse as mistralFromProviderResponse,
  toProviderPayload as mistralToProviderPayload,
} from './mistral.js'
export { Provider } from '../types.js'

// Pure request/response translators (F-ADP-03): no network, one pair per provider wire format.
export {
  fromProviderResponse as openaiFromProviderResponse,
  toProviderPayload as openaiToProviderPayload,
} from './openai.js'
export {
  fromProviderResponse as azureOpenaiFromProviderResponse,
  toProviderPayload as azureOpenaiToProviderPayload,
} from './azure-openai.js'
export {
  fromProviderResponse as anthropicFromProviderResponse,
  toProviderPayload as anthropicToProviderPayload,
} from './anthropic.js'
export {
  fromProviderResponse as geminiFromProviderResponse,
  toProviderPayload as geminiToProviderPayload,
} from './gemini.js'
export {
  fromProviderResponse as ollamaFromProviderResponse,
  toProviderPayload as ollamaToProviderPayload,
} from './ollama.js'
export {
  extractGroundingMetadata as extractDiscoveryEngineGrounding,
  fromProviderResponse as discoveryEngineFromProviderResponse,
  toProviderPayload as discoveryEngineToProviderPayload,
} from './discovery-engine.js'

/** Instantiate the default adapter for a provider id. */
export function buildAdapter(
  provider: Provider | string,
  pricing?: PricingProvider,
): ProviderAdapter {
  const p = coerceProvider(provider)
  const opts = pricing ? { pricing } : {}
  switch (p) {
    case Provider.OPENAI:
      return openaiAdapter(opts)
    case Provider.ANTHROPIC:
      return anthropicAdapter(opts)
    case Provider.GEMINI:
      return geminiAdapter(opts)
    case Provider.AZURE_OPENAI:
      return azureOpenaiAdapter(opts)
    case Provider.BEDROCK:
      return bedrockAdapter(opts)
    case Provider.MISTRAL:
      return mistralAdapter(opts)
    case Provider.VLLM:
      return vllmAdapter(opts)
    case Provider.TGI:
      return tgiAdapter(opts)
    case Provider.DISCOVERY_ENGINE:
      return discoveryEngineAdapter(opts)
    case Provider.OPENROUTER:
      return openrouterAdapter(opts)
    case Provider.OLLAMA:
      return ollamaAdapter(opts)
    case Provider.MOCK:
      return mockProvider(opts)
    default:
      throw new ConfigurationError(
        `Provider '${p}' has no registered default adapter`,
      )
  }
}
