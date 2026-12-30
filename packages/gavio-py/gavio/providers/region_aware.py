"""Explicit endpoint-region declaration for provider adapters (F-RES-01)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterable

from ..exceptions import ConfigurationError
from ..request import GavioRequest
from ..residency import EndpointRegion, normalize_endpoint_regions
from ..response import GavioResponse
from .base import ProviderAdapter


class RegionAwareAdapter(ProviderAdapter):
    """Delegate to an adapter while declaring every region its endpoint may use."""

    def __init__(
        self,
        adapter: ProviderAdapter,
        endpoint_regions: Iterable[EndpointRegion | dict[str, str]],
    ) -> None:
        super().__init__()
        if adapter is None:
            raise ConfigurationError("region-aware adapter delegate must not be null")
        self._adapter = adapter
        self._endpoint_regions = normalize_endpoint_regions(endpoint_regions)
        if not self._endpoint_regions:
            raise ConfigurationError("a region-aware adapter needs at least one endpoint region")

    @property
    def provider_name(self) -> str:
        return self._adapter.provider_name

    @property
    def endpoint_regions(self) -> tuple[EndpointRegion, ...]:
        return self._endpoint_regions

    @property
    def supports_pdfs(self) -> bool:
        return self._adapter.supports_pdfs

    def endpoint_regions_for(self, request: GavioRequest) -> tuple[EndpointRegion, ...]:
        # A provider with request-dependent routing must retain its own policy.
        if type(self._adapter).endpoint_regions_for is not ProviderAdapter.endpoint_regions_for:
            return self._adapter.endpoint_regions_for(request)
        return self._endpoint_regions

    @property
    def reported_model_version(self) -> str | None:
        return self._adapter.reported_model_version

    async def complete(self, request: GavioRequest) -> GavioResponse:
        return await self._adapter.complete(request)

    async def embed(self, request: GavioRequest) -> GavioResponse:
        return await self._adapter.embed(request)

    async def health_check(self) -> bool:
        return await self._adapter.health_check()

    async def stream(self, request: GavioRequest) -> AsyncIterator[str]:
        async for chunk in self._adapter.stream(request):
            yield chunk

    def build_stream_response(
        self, request: GavioRequest, content: str, started_at: float
    ) -> GavioResponse:
        return self._adapter.build_stream_response(request, content, started_at)


def with_endpoint_regions(
    adapter: ProviderAdapter,
    endpoint_regions: Iterable[EndpointRegion | dict[str, str]],
) -> RegionAwareAdapter:
    """Declare the provider endpoint regions used by this adapter instance."""
    return RegionAwareAdapter(adapter, endpoint_regions)
