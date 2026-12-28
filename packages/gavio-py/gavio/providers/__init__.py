"""Provider adapters and the provider registry."""

from __future__ import annotations

from collections.abc import Callable

from ..exceptions import ConfigurationError
from ..pricing import PricingProvider
from ..types import Provider
from .anthropic import AnthropicAdapter
from .azure_openai import AzureOpenAIAdapter
from .base import ProviderAdapter
from .bedrock import BedrockAdapter
from .discovery_engine import DiscoveryEngineAdapter
from .gemini import GeminiAdapter
from .mistral import MistralAdapter
from .mock import MockProvider
from .ollama import OllamaAdapter
from .openai import OpenAIAdapter
from .openrouter import OpenRouterAdapter
from .region_aware import RegionAwareAdapter, with_endpoint_regions
from .vllm_tgi import TGIAdapter, VLLMAdapter

__all__ = [
    "Provider",
    "ProviderAdapter",
    "MockProvider",
    "OpenAIAdapter",
    "AnthropicAdapter",
    "GeminiAdapter",
    "AzureOpenAIAdapter",
    "BedrockAdapter",
    "MistralAdapter",
    "VLLMAdapter",
    "TGIAdapter",
    "DiscoveryEngineAdapter",
    "OllamaAdapter",
    "OpenRouterAdapter",
    "RegionAwareAdapter",
    "with_endpoint_regions",
    "build_adapter",
]

AdapterFactory = Callable[..., ProviderAdapter]

# Provider -> adapter factory.
# v0.1.0: OpenAI, Anthropic, Mock. v0.2.0 adds Gemini, Azure OpenAI, Ollama.
_REGISTRY: dict[Provider, AdapterFactory] = {
    Provider.OPENAI: OpenAIAdapter,
    Provider.ANTHROPIC: AnthropicAdapter,
    Provider.GEMINI: GeminiAdapter,
    Provider.AZURE_OPENAI: AzureOpenAIAdapter,
    Provider.BEDROCK: BedrockAdapter,
    Provider.MISTRAL: MistralAdapter,
    Provider.VLLM: VLLMAdapter,
    Provider.TGI: TGIAdapter,
    Provider.DISCOVERY_ENGINE: DiscoveryEngineAdapter,
    Provider.OPENROUTER: OpenRouterAdapter,
    Provider.OLLAMA: OllamaAdapter,
    Provider.MOCK: MockProvider,
}


def build_adapter(
    provider: Provider | str,
    pricing: PricingProvider | None = None,
) -> ProviderAdapter:
    """Instantiate the default adapter for a provider id."""
    provider = Provider.coerce(provider)
    factory = _REGISTRY.get(provider)
    if factory is None:
        available = ", ".join(p.value for p in _REGISTRY)
        raise ConfigurationError(
            f"Provider {provider.value!r} is not available in this SDK (available: {available})"
        )
    return factory(pricing=pricing)
