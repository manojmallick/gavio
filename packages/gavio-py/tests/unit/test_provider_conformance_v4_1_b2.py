"""Offline provider response fixtures for the v4.1 B2 current-path baseline."""

from __future__ import annotations

import asyncio
import copy
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from gavio import (
    CancellationToken,
    Gateway,
    ProviderCancelledError,
    ProviderError,
    ProviderUnavailableError,
    RateLimitError,
    ResidencyPolicyBlockedError,
    ServerError,
    with_endpoint_regions,
)
from gavio.pricing import PricingProvider
from gavio.providers import anthropic as anthropic_module
from gavio.providers import azure_openai as azure_module
from gavio.providers import gemini as gemini_module
from gavio.providers import ollama as ollama_module
from gavio.providers import openai as openai_module
from gavio.providers import openrouter as openrouter_module
from gavio.providers.anthropic import AnthropicAdapter
from gavio.providers.azure_openai import AzureOpenAIAdapter
from gavio.providers.gemini import GeminiAdapter
from gavio.providers.ollama import OllamaAdapter
from gavio.providers.openai import OpenAIAdapter
from gavio.providers.openrouter import OpenRouterAdapter
from gavio.request import GavioRequest
from gavio.residency import EndpointRegion
from gavio.types import Provider

VECTOR_PATH = (
    Path(__file__).resolve().parents[4]
    / "test-vectors"
    / "provider-adapters"
    / "v4.1-b2.json"
)
VECTORS = json.loads(VECTOR_PATH.read_text())

_ADAPTERS = {
    "openai": (OpenAIAdapter, openai_module),
    "anthropic": (AnthropicAdapter, anthropic_module),
    "gemini": (GeminiAdapter, gemini_module),
    "azure_openai": (AzureOpenAIAdapter, azure_module),
    "openrouter": (OpenRouterAdapter, openrouter_module),
    "ollama": (OllamaAdapter, ollama_module),
}


def _adapter(
    provider: str,
    base_url: str = "http://fixture.invalid",
    timeout_seconds: float = 30.0,
    pricing: PricingProvider | None = None,
):
    adapter_type, _ = _ADAPTERS[provider]
    if provider == "openai":
        return adapter_type(
            api_key="offline", base_url=f"{base_url}/v1", timeout_seconds=timeout_seconds,
            pricing=pricing,
        )
    if provider == "anthropic":
        return adapter_type(
            api_key="offline", base_url=f"{base_url}/v1", timeout_seconds=timeout_seconds,
            pricing=pricing,
        )
    if provider == "gemini":
        return adapter_type(
            api_key="offline", base_url=base_url, timeout_seconds=timeout_seconds, pricing=pricing
        )
    if provider == "azure_openai":
        return adapter_type(
            api_key="offline",
            endpoint=base_url,
            deployment="b2-deployment",
            api_version="2026-01-01",
            timeout_seconds=timeout_seconds,
            pricing=pricing,
        )
    if provider == "openrouter":
        return adapter_type(
            api_key="offline", base_url=f"{base_url}/api/v1", timeout_seconds=timeout_seconds,
            pricing=pricing,
        )
    return adapter_type(base_url=base_url, timeout_seconds=timeout_seconds, pricing=pricing)


def _request(
    case: dict[str, Any], cancellation_token: CancellationToken | None = None
) -> GavioRequest:
    return GavioRequest(
        messages=[{"role": "user", "content": "B2 fixture prompt"}],
        model=case["model"],
        provider=Provider.coerce(case["provider"]),
        cancellation_token=cancellation_token,
    )


def _without_usage(case: dict[str, Any]) -> dict[str, Any]:
    response = copy.deepcopy(case["response"])
    if case["provider"] in {"openai", "azure_openai", "openrouter"}:
        response.pop("usage", None)
    elif case["provider"] == "anthropic":
        response.pop("usage", None)
    elif case["provider"] == "gemini":
        response.pop("usageMetadata", None)
    else:
        response.pop("prompt_eval_count", None)
        response.pop("eval_count", None)
    return response


class _ScriptedServer:
    def __init__(self, *, status: int = 200, body: str = "{}", delay: float = 0.0) -> None:
        self.dispatches = 0
        self.dispatch_event = threading.Event()
        self.response_finished = threading.Event()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                owner.dispatches += 1
                owner.dispatch_event.set()
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
                if delay:
                    time.sleep(delay)
                encoded = body.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("x-request-id", "b2-scripted-request")
                self.end_headers()
                try:
                    self.wfile.write(encoded)
                except OSError:
                    pass
                finally:
                    owner.response_finished.set()

            def log_message(self, _format: str, *_args: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=1)


@pytest.mark.asyncio
@pytest.mark.parametrize("case", VECTORS["successCases"], ids=lambda case: case["provider"])
async def test_complete_success_uses_local_scripted_response(
    case: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, module = _ADAPTERS[case["provider"]]
    captured: dict[str, Any] = {}

    async def fake_post_json(url, payload, headers, timeout=30.0):
        captured.update(url=url, payload=payload, headers=headers, timeout=timeout)
        return copy.deepcopy(case["response"])

    monkeypatch.setattr(module, "post_json", fake_post_json)
    response = await _adapter(case["provider"]).complete(_request(case))

    expected = case["expected"]
    assert response.content == expected["content"]
    assert response.usage.prompt_tokens == expected["promptTokens"]
    assert response.usage.completion_tokens == expected["completionTokens"]
    assert response.model_version == expected["modelVersion"]
    assert response.metadata["usageBasis"] == "provider-reported"
    assert isinstance(response.metadata["gavioCostAssessment"], dict)
    assert response.metadata["gavioCostAssessment"].get("status") in {
        "priced",
        "free",
        "unknown",
        "ambiguous",
    }
    assert captured["url"].startswith("http://fixture.invalid/")
    assert captured["payload"]


@pytest.mark.asyncio
@pytest.mark.parametrize("case", VECTORS["successCases"], ids=lambda case: case["provider"])
async def test_missing_provider_usage_is_preserved_as_unknown(
    case: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, module = _ADAPTERS[case["provider"]]

    async def fake_post_json(*_args, **_kwargs):
        return _without_usage(case)

    monkeypatch.setattr(module, "post_json", fake_post_json)
    response = await _adapter(case["provider"]).complete(_request(case))

    assert response.metadata["usageBasis"] == "unknown"
    assessment = response.metadata["gavioCostAssessment"]
    assert assessment["status"] == "unknown"
    assert assessment["amount"] is None
    assert assessment["amountUsd"] is None
    assert assessment["reason"] == "provider-usage-unavailable"


@pytest.mark.parametrize("case", VECTORS["successCases"], ids=lambda case: case["provider"])
@pytest.mark.parametrize("scenario", ["stream.delta", "stream.terminal-usage"])
async def test_streaming_is_explicitly_unsupported_before_dispatch(
    case: dict[str, Any], scenario: str
) -> None:
    del scenario
    adapter = _adapter(case["provider"])
    with pytest.raises(ProviderError, match="does not support streaming"):
        async for _ in adapter.stream(_request(case)):
            pass


@pytest.mark.asyncio
@pytest.mark.parametrize("case", VECTORS["successCases"], ids=lambda case: case["provider"])
async def test_unsupported_embeddings_fail_before_provider_dispatch(
    case: dict[str, Any]
) -> None:
    with pytest.raises(ProviderError, match="does not support embeddings"):
        await _adapter(case["provider"]).embed(_request(case))


@pytest.mark.asyncio
@pytest.mark.parametrize("case", VECTORS["successCases"], ids=lambda case: case["provider"])
@pytest.mark.parametrize("declared_region", [None, "us"])
async def test_residency_denials_happen_before_provider_dispatch(
    case: dict[str, Any], monkeypatch: pytest.MonkeyPatch, declared_region: str | None
) -> None:
    _, module = _ADAPTERS[case["provider"]]
    dispatches = 0

    async def fake_post_json(*_args, **_kwargs):
        nonlocal dispatches
        dispatches += 1
        return copy.deepcopy(case["response"])

    monkeypatch.setattr(module, "post_json", fake_post_json)
    adapter = _adapter(case["provider"])
    if declared_region:
        adapter = with_endpoint_regions(adapter, [EndpointRegion("us-east-1", declared_region)])
    gateway = Gateway.builder().adapter(adapter).model(case["model"]).build()

    with pytest.raises(ResidencyPolicyBlockedError):
        await gateway.complete([{"role": "user", "content": "B2 fixture prompt"}], residency="eu")

    assert dispatches == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("case", VECTORS["successCases"], ids=lambda case: case["provider"])
async def test_pricing_metadata_keeps_known_and_unknown_rates_explicit(
    case: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, module = _ADAPTERS[case["provider"]]
    response_payload = copy.deepcopy(case["response"])

    async def fake_post_json(*_args, **_kwargs):
        return copy.deepcopy(response_payload)

    monkeypatch.setattr(module, "post_json", fake_post_json)
    pricing = PricingProvider(prices={case["expected"]["modelVersion"]: ("0.001", "0.002")})
    priced = await _adapter(case["provider"], pricing=pricing).complete(_request(case))
    priced_assessment = priced.metadata["gavioCostAssessment"]
    assert priced_assessment["status"] == "priced"
    assert priced_assessment["amountUsd"] is not None
    assert priced_assessment["resolutionSource"] == "caller-override"

    if case["provider"] == "gemini":
        response_payload["modelVersion"] = "b2-unpriced-model"
    else:
        response_payload["model"] = "b2-unpriced-model"
    unpriced = await _adapter(case["provider"]).complete(_request(case))
    unpriced_assessment = unpriced.metadata["gavioCostAssessment"]
    assert unpriced_assessment["status"] == "unknown"
    assert unpriced_assessment["amountUsd"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("case", VECTORS["successCases"], ids=lambda case: case["provider"])
@pytest.mark.parametrize(
    "status,expected_error",
    [(401, ProviderUnavailableError), (429, RateLimitError), (500, ServerError)],
)
async def test_error_mapping_uses_local_scripted_http(
    case: dict[str, Any], status: int, expected_error: type[Exception]
) -> None:
    server = _ScriptedServer(status=status, body='{"error":"scripted"}')
    try:
        with pytest.raises(expected_error) as caught:
            await _adapter(case["provider"], server.url).complete(_request(case))
        assert caught.value.status_code == status
        assert caught.value.provider_request_id == "b2-scripted-request"
        assert server.dispatches == 1
    finally:
        server.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("case", VECTORS["successCases"], ids=lambda case: case["provider"])
async def test_timeout_is_enforced_by_local_scripted_http(case: dict[str, Any]) -> None:
    server = _ScriptedServer(body=json.dumps(case["response"]), delay=0.15)
    try:
        with pytest.raises(ProviderUnavailableError, match="request timed out"):
            await _adapter(case["provider"], server.url, timeout_seconds=0.02).complete(
                _request(case)
            )
        assert server.dispatches == 1
    finally:
        server.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("case", VECTORS["successCases"], ids=lambda case: case["provider"])
async def test_cancellation_before_dispatch_keeps_provider_call_unsent(
    case: dict[str, Any],
) -> None:
    server = _ScriptedServer(body=json.dumps(case["response"]))
    token = CancellationToken()
    token.cancel()
    gateway = (
        Gateway.builder()
        .adapter(_adapter(case["provider"], server.url))
        .model(case["model"])
        .build()
    )
    try:
        with pytest.raises(ProviderCancelledError) as caught:
            await gateway.complete(
                [{"role": "user", "content": "B2 fixture prompt"}], cancellation_token=token
            )
        assert caught.value.provider_dispatched is False
        assert caught.value.cost_assessment["status"] == "not-applicable"
        assert server.dispatches == 0
    finally:
        server.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("case", VECTORS["successCases"], ids=lambda case: case["provider"])
async def test_cancellation_after_dispatch_reports_unknown_spend(
    case: dict[str, Any],
) -> None:
    server = _ScriptedServer(body=json.dumps(case["response"]), delay=0.15)
    token = CancellationToken()
    gateway = (
        Gateway.builder()
        .adapter(_adapter(case["provider"], server.url))
        .model(case["model"])
        .build()
    )
    try:
        call = asyncio.create_task(
            gateway.complete(
                [{"role": "user", "content": "B2 fixture prompt"}], cancellation_token=token
            )
        )
        assert await asyncio.to_thread(server.dispatch_event.wait, 1)
        token.cancel()
        with pytest.raises(ProviderCancelledError) as caught:
            await call
        assert caught.value.provider_dispatched is True
        assert caught.value.cost_assessment["status"] == "unknown"
        assert caught.value.cost_assessment["amountUsd"] is None
        assert caught.value.cost_assessment["reason"] == "provider-acceptance-unknown"
        assert server.dispatches == 1
        await asyncio.to_thread(server.response_finished.wait, 1)
    finally:
        server.close()
