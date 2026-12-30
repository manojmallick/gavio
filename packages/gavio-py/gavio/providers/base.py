"""ProviderAdapter ABC and shared response-building helpers."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator

from ..exceptions import ConfigurationError, ProviderError
from ..pricing import PricingProvider, UsageBreakdown, estimate_tokens
from ..request import GavioRequest
from ..residency import EndpointRegion
from ..response import GavioResponse
from ..tool_calling import ProviderCompletion
from ..types import TokenUsage


class ProviderAdapter(ABC):
    """Adapter to one LLM provider. All adapters share a pricing provider."""

    def __init__(self, pricing: PricingProvider | None = None) -> None:
        self._pricing = pricing or PricingProvider()

    @property
    @abstractmethod
    def provider_name(self) -> str: ...

    @abstractmethod
    async def complete(self, request: GavioRequest) -> GavioResponse: ...

    async def stream(self, request: GavioRequest) -> AsyncIterator[str]:
        raise ProviderError(f"{self.provider_name} does not support streaming")
        yield ""  # pragma: no cover - makes this an async generator

    async def embed(self, request: GavioRequest) -> GavioResponse:
        """Embed the request's message contents (F-SEC-10). Optional per adapter."""
        from ..exceptions import ProviderError

        raise ProviderError(f"{self.provider_name} does not support embeddings")

    @abstractmethod
    async def health_check(self) -> bool: ...

    @property
    def reported_model_version(self) -> str | None:
        return None

    @property
    def supports_pdfs(self) -> bool:
        """Whether this adapter maps sanitized request PDFs to its provider wire format."""
        return False

    @property
    def endpoint_regions(self) -> tuple[EndpointRegion, ...]:
        """Explicit endpoint region declarations, empty when the location is unknown."""
        return ()

    def endpoint_regions_for(self, request: GavioRequest) -> tuple[EndpointRegion, ...]:
        """Resolve endpoint locations for a request whose route may be model-specific."""
        return self.endpoint_regions

    def build_stream_response(
        self, request: GavioRequest, content: str, started_at: float
    ) -> GavioResponse:
        """Build a response from a fully buffered stream (F-REL-06).

        Streamed chunks carry text only, so token usage is estimated from the
        assembled prompt and content.
        """
        usage = TokenUsage(
            prompt_tokens=estimate_tokens(request.prompt_text()),
            completion_tokens=estimate_tokens(content),
        )
        model_version = self.reported_model_version or request.model
        return self._build_response(
            request, content, usage, model_version, started_at, usage_basis="estimated-from-text"
        )

    def _build_embed_response(
        self,
        request: GavioRequest,
        vectors: list[list[float]],
        usage: TokenUsage,
        model_version: str,
        started_at: float,
        *,
        usage_basis: str = "provider-reported",
    ) -> GavioResponse:
        """Build an embedding response — empty content, one vector per input."""
        response = self._build_response(
            request,
            "",
            usage,
            model_version,
            started_at,
            operation="embedding",
            usage_basis=usage_basis,
        )
        response.embeddings = vectors
        return response

    def _build_completion_response(
        self,
        request: GavioRequest,
        completion: ProviderCompletion,
        started_at: float,
    ) -> GavioResponse:
        """Build a response from a parsed provider completion, tool calls included."""
        response = self._build_response(
            request,
            completion.content,
            completion.usage,
            completion.model_version or request.model,
            started_at,
            usage_basis=completion.usage_basis,
            usage_breakdown=(
                UsageBreakdown(
                    input_tokens=int(
                        completion.usage_breakdown.get(
                            "inputTokens", completion.usage.prompt_tokens
                        )
                    ),
                    output_tokens=int(
                        completion.usage_breakdown.get(
                            "outputTokens", completion.usage.completion_tokens
                        )
                    ),
                    cache_read_tokens=int(completion.usage_breakdown.get("cacheReadTokens", 0)),
                    cache_write_tokens=int(completion.usage_breakdown.get("cacheWriteTokens", 0)),
                    input_basis=str(completion.usage_breakdown.get("inputBasis", "exclusive")),
                )
                if completion.usage_breakdown is not None
                else None
            ),
        )
        response.tool_calls = list(completion.tool_calls)
        response.finish_reason = completion.finish_reason
        if completion.provider_request_id:
            response.metadata["providerRequestId"] = completion.provider_request_id
        if completion.provider_status_code is not None:
            response.metadata["providerStatusCode"] = completion.provider_status_code
        return response

    def _build_response(
        self,
        request: GavioRequest,
        content: str,
        usage: TokenUsage,
        model_version: str,
        started_at: float,
        *,
        usage_breakdown: UsageBreakdown | None = None,
        operation: str = "chat",
        usage_basis: str = "provider-reported",
    ) -> GavioResponse:
        latency_ms = int((time.monotonic() - started_at) * 1000)
        assessment = self._pricing.assess(
            model_version or request.model,
            usage_breakdown or usage,
            provider=self.provider_name,
            operation=operation,
            requested_model=request.model,
        )
        cost_usd = (
            float(assessment.amount_usd)
            if assessment.amount_usd is not None and assessment.currency == "USD"
            else self._pricing.estimate(request.model, usage)
        )
        assessment_data = assessment.to_dict()
        if usage_basis == "unknown":
            assessment_data["status"] = "unknown"
            assessment_data["amount"] = None
            assessment_data["amountUsd"] = None
            assessment_data["reason"] = "provider-usage-unavailable"
        elif usage_basis == "estimated-from-text" and assessment.status != "free":
            assessment_data["estimatedAmount"] = assessment_data.get("amount")
            assessment_data["status"] = "unknown"
            assessment_data["amount"] = None
            assessment_data["amountUsd"] = None
            assessment_data["reason"] = "final-provider-usage-unavailable"
        metadata = {"gavioCostAssessment": assessment_data, "usageBasis": usage_basis}
        return GavioResponse(
            trace_id=request.trace_id,
            content=content,
            model=request.model,
            provider=self.provider_name,
            model_version=model_version or request.model,
            usage=usage,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
            metadata=metadata,
        )


def assert_pdf_support(adapter: ProviderAdapter, request: GavioRequest) -> None:
    """Fail before dispatch when an adapter has not declared PDF wire support."""
    if request.pdfs and not adapter.supports_pdfs:
        raise ConfigurationError(
            f"{adapter.provider_name} does not declare PDF support; "
            "provide an adapter with supports_pdfs=True"
        )
