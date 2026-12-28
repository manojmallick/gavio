"""DiscoveryEngineAdapter — Google Cloud Discovery Engine / Vertex AI Search.

Supports both Grounded Conversational Answer (``:answer``, default) and
Enterprise Search (``:search``), storing extracted citations and document
references on ``GavioResponse.metadata["grounding"]`` while keeping
``to_provider_payload`` / ``from_provider_response`` pure for testing.
"""

from __future__ import annotations

import inspect
import os
import time
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from ..exceptions import ConfigurationError
from ..pricing import PricingProvider, estimate_tokens
from ..request import GavioRequest
from ..response import GavioResponse
from ..tool_calling import ProviderCompletion
from ..types import FinishReason, Message, TokenUsage
from ._http import cancellation_kwargs, post_json
from .base import ProviderAdapter

__all__ = [
    "DiscoveryEngineAdapter",
    "DiscoveryEngineMode",
    "extract_grounding_metadata",
    "from_provider_response",
    "to_provider_payload",
]

_DEFAULT_BASE_URL = "https://discoveryengine.googleapis.com"

DiscoveryEngineMode = Literal["answer", "search"]
TokenProvider = Callable[[], str | Awaitable[str]]


def _extract_prompt_parts(messages: list[Message]) -> tuple[str, str | None]:
    systems: list[str] = []
    last_user = ""
    for msg in messages:
        text = str(msg.get("content") or "")
        role = msg.get("role")
        if role == "system":
            if text:
                systems.append(text)
        elif role == "user":
            last_user = text
    fallback = "\n".join(str(m.get("content") or "") for m in messages if m.get("content"))
    preamble = "\n".join(systems) if systems else None
    return (last_user or fallback), preamble


def to_provider_payload(
    request: GavioRequest,
    *,
    mode: DiscoveryEngineMode = "answer",
    include_citations: bool = True,
    ignore_adversarial_query: bool = True,
    page_size: int = 5,
) -> dict[str, Any]:
    """Build a Discovery Engine ``:answer`` or ``:search`` request payload."""
    query, preamble = _extract_prompt_parts(request.messages)
    if mode == "search":
        return {
            "query": query,
            "pageSize": page_size,
            "contentSearchSpec": {
                "snippetSpec": {"returnSnippet": True},
                "summarySpec": {
                    "summaryResultCount": page_size,
                    "includeCitations": include_citations,
                    "ignoreAdversarialQuery": ignore_adversarial_query,
                },
            },
        }

    answer_spec: dict[str, Any] = {
        "includeCitations": include_citations,
        "ignoreAdversarialQuery": ignore_adversarial_query,
    }
    if preamble:
        answer_spec["promptSpec"] = {"preamble": preamble}
    return {
        "query": {"text": query},
        "answerGenerationSpec": answer_spec,
    }


def extract_grounding_metadata(payload: dict[str, Any]) -> dict[str, Any]:
    """Extract citations and source document references from a Discovery Engine response."""
    answer = payload.get("answer")
    if isinstance(answer, dict):
        raw_refs = answer.get("references") or []
        references: list[dict[str, str | None]] = []
        for ref in raw_refs:
            chunk = ref.get("chunkInfo") or {}
            doc_meta = chunk.get("documentMetadata") or {}
            struct = ref.get("structuredDocumentInfo") or {}
            references.append(
                {
                    "document": doc_meta.get("document") or struct.get("document"),
                    "title": (
                        doc_meta.get("title")
                        or (struct.get("structData") or {}).get("title")
                        or struct.get("title")
                    ),
                    "uri": (
                        doc_meta.get("uri")
                        or (struct.get("structData") or {}).get("uri")
                        or struct.get("uri")
                    ),
                }
            )
        citations = answer.get("citations") or []
        return {
            "mode": "answer",
            "state": answer.get("state"),
            "citationCount": len(citations),
            "referenceCount": len(references),
            "references": references,
        }

    results = payload.get("results") or []
    summary = payload.get("summary") or {}
    cite_meta = (summary.get("summaryWithMetadata") or {}).get("citationMetadata") or {}
    citations = cite_meta.get("citations") or []
    references = []
    for item in results:
        doc = item.get("document") or {}
        struct = doc.get("structData") or {}
        derived = doc.get("derivedStructData") or {}
        references.append(
            {
                "document": doc.get("name") or doc.get("id"),
                "title": struct.get("title") or derived.get("title"),
                "uri": struct.get("uri") or derived.get("uri") or derived.get("link"),
            }
        )
    return {
        "mode": "search",
        "state": None,
        "citationCount": len(citations),
        "referenceCount": len(references),
        "references": references,
    }


def from_provider_response(payload: dict[str, Any], prompt_text: str = "") -> ProviderCompletion:
    """Parse a Discovery Engine ``:answer`` or ``:search`` payload into a completion."""
    answer = payload.get("answer") or {}
    summary = payload.get("summary") or {}
    content = str(answer.get("answerText") or summary.get("summaryText") or "")
    return ProviderCompletion(
        content=content,
        tool_calls=[],
        finish_reason=FinishReason.STOP,
        usage=TokenUsage(
            prompt_tokens=estimate_tokens(prompt_text),
            completion_tokens=estimate_tokens(content),
        ),
        provider_request_id=payload.get("__gavioProviderRequestId"),
        provider_status_code=payload.get("__gavioProviderStatusCode"),
        usage_basis="estimated-from-text",
    )


class DiscoveryEngineAdapter(ProviderAdapter):
    """Google Cloud Discovery Engine / Vertex AI Search adapter."""

    def __init__(
        self,
        project_id: str | None = None,
        engine_id: str | None = None,
        *,
        location: str = "global",
        collection: str = "default_collection",
        serving_config: str = "default_search",
        mode: DiscoveryEngineMode = "answer",
        access_token: str | None = None,
        token_provider: TokenProvider | None = None,
        base_url: str = _DEFAULT_BASE_URL,
        timeout_seconds: float = 30.0,
        include_citations: bool = True,
        ignore_adversarial_query: bool = True,
        page_size: int = 5,
        pricing: PricingProvider | None = None,
    ) -> None:
        super().__init__(pricing)
        self.project_id = (
            project_id
            or os.environ.get("DISCOVERY_ENGINE_PROJECT_ID")
            or os.environ.get("GOOGLE_CLOUD_PROJECT")
        )
        self.engine_id = engine_id or os.environ.get("DISCOVERY_ENGINE_ENGINE_ID")
        self.location = location
        self.collection = collection
        self.serving_config = serving_config
        self.mode: DiscoveryEngineMode = mode
        self._access_token = (
            access_token
            or os.environ.get("DISCOVERY_ENGINE_ACCESS_TOKEN")
            or os.environ.get("GOOGLE_OAUTH_ACCESS_TOKEN")
        )
        self._token_provider = token_provider
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.include_citations = include_citations
        self.ignore_adversarial_query = ignore_adversarial_query
        self.page_size = page_size

    @property
    def provider_name(self) -> str:
        return "discovery_engine"

    def url(self, mode: DiscoveryEngineMode | None = None) -> str:
        target = mode or self.mode
        return (
            f"{self.base_url}/v1/projects/{self.project_id}/locations/{self.location}"
            f"/collections/{self.collection}/engines/{self.engine_id}"
            f"/servingConfigs/{self.serving_config}:{target}"
        )

    def headers(self, token: str) -> dict[str, str]:
        out = {"Authorization": f"Bearer {token}"}
        if self.project_id:
            out["X-Goog-User-Project"] = self.project_id
        return out

    async def _resolve_token(self) -> str:
        if self._token_provider is not None:
            result = self._token_provider()
            if inspect.isawaitable(result):
                return await result
            return result
        if self._access_token:
            return self._access_token
        raise ConfigurationError(
            "DiscoveryEngineAdapter requires access_token, token_provider, or "
            "DISCOVERY_ENGINE_ACCESS_TOKEN"
        )

    async def complete(self, request: GavioRequest) -> GavioResponse:
        if not self.project_id or not self.engine_id:
            raise ConfigurationError("DiscoveryEngineAdapter requires project_id and engine_id")
        token = await self._resolve_token()
        payload = to_provider_payload(
            request,
            mode=self.mode,
            include_citations=self.include_citations,
            ignore_adversarial_query=self.ignore_adversarial_query,
            page_size=self.page_size,
        )
        started = time.monotonic()
        data = await post_json(
            self.url(self.mode),
            payload,
            self.headers(token),
            timeout=self.timeout_seconds,
            **cancellation_kwargs(request.cancellation_token),
        )
        response = self._build_completion_response(
            request,
            from_provider_response(data, request.prompt_text()),
            started,
        )
        response.metadata["grounding"] = extract_grounding_metadata(data)
        return response

    async def health_check(self) -> bool:
        return bool(
            self.project_id
            and self.engine_id
            and (self._access_token or self._token_provider)
        )
