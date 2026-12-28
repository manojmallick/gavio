from __future__ import annotations

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from gavio import CancellationToken, GavioRequest, Provider
from gavio.exceptions import (
    ConfigurationError,
    MalformedToolCallError,
    ProviderCancelledError,
    ProviderUnavailableError,
    RateLimitError,
    ResidencyPolicyBlockedError,
)
from gavio.gateway import Gateway
from gavio.providers import MistralAdapter, build_adapter
from gavio.providers.mistral import from_provider_response, to_provider_payload

VECTORS = json.loads(
    (
        Path(__file__).parents[4] / "test-vectors/provider-adapters/v4.1-fadp06-mistral.json"
    ).read_text()
)
TOKEN = "fixture-mistral-secret"


class _Server:
    def __init__(
        self,
        *,
        response: dict[str, Any] | None = None,
        status: int = 200,
        stream: bool = False,
        delay_seconds: float = 0,
    ) -> None:
        self.response = response or VECTORS["successResponse"]
        self.status = status
        self.stream = stream
        self.delay_seconds = delay_seconds
        self.path = ""
        self.auth = ""
        self.body: dict[str, Any] = {}
        self.dispatches = 0
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                owner.dispatches += 1
                owner.path = self.path
                owner.auth = self.headers.get("Authorization", "")
                owner.body = json.loads(
                    self.rfile.read(int(self.headers.get("Content-Length", "0")))
                )
                self.send_response(owner.status)
                self.send_header("x-request-id", "mistral-fixture-request")
                if owner.stream:
                    self.send_header("Content-Type", "text/event-stream")
                    body = "".join(
                        f"data: {json.dumps(event)}\n\n" for event in VECTORS["streamEvents"]
                    )
                    body += "data: [DONE]\n\n"
                else:
                    self.send_header("Content-Type", "application/json")
                    body = json.dumps(owner.response)
                encoded = body.encode()
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                if owner.delay_seconds:
                    time.sleep(owner.delay_seconds)
                try:
                    self.wfile.write(encoded)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def log_message(self, *_args: Any) -> None:
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}/v1"

    def __enter__(self) -> _Server:
        self.thread.start()
        return self

    def __exit__(self, *_args: Any) -> None:
        self.server.shutdown()
        self.thread.join(timeout=1)
        self.server.server_close()


def _request(vector: dict[str, Any] | None = None, **overrides: Any) -> GavioRequest:
    source = vector or VECTORS["request"]
    return GavioRequest(
        messages=source["messages"],
        model=source["model"],
        provider=Provider.MISTRAL,
        options=source.get("options", {}),
        tools=source.get("tools"),
        tool_choice=source.get("toolChoice"),
        **overrides,
    )


def _adapter(base_url: str | None = None, **kwargs: Any) -> MistralAdapter:
    return MistralAdapter(api_key=TOKEN, base_url=base_url, **kwargs)


def test_shared_native_request_response_tool_and_finish_reason_vectors() -> None:
    assert to_provider_payload(_request()) == VECTORS["expectedRequest"]
    assert to_provider_payload(_request(VECTORS["toolRequest"])) == VECTORS["expectedToolRequest"]
    response = from_provider_response(VECTORS["successResponse"])
    assert response.content == VECTORS["expectedResponse"]["content"]
    assert response.finish_reason.value == VECTORS["expectedResponse"]["finishReason"]
    assert response.usage.prompt_tokens == VECTORS["expectedResponse"]["promptTokens"]
    assert response.usage.completion_tokens == VECTORS["expectedResponse"]["completionTokens"]
    assert response.model_version == VECTORS["expectedResponse"]["modelVersion"]
    tool = from_provider_response(VECTORS["toolResponse"])
    assert tool.tool_calls[0].to_dict() == VECTORS["expectedToolResponse"]["toolCalls"][0]
    for case in VECTORS["finishReasonCases"]:
        payload = {
            **VECTORS["successResponse"],
            "choices": [
                {**VECTORS["successResponse"]["choices"][0], "finish_reason": case["native"]}
            ],
        }
        assert from_provider_response(payload).finish_reason.value == case["expected"]
    with pytest.raises(MalformedToolCallError):
        from_provider_response(
            {"choices": [{"message": {"tool_calls": [{"function": {"arguments": "{}"}}]}}]}
        )


def test_native_http_auth_metadata_and_usage_basis() -> None:
    with _Server() as server:
        response = asyncio.run(_adapter(server.base_url).complete(_request()))
    assert response.content == VECTORS["expectedResponse"]["content"]
    assert response.metadata["usageBasis"] == "provider-reported"
    assert response.metadata["providerRequestId"] == "mistral-fixture-request"
    assert response.metadata["providerStatusCode"] == 200
    assert server.path == "/v1/chat/completions"
    assert server.auth == f"Bearer {TOKEN}"

    with _Server(response=VECTORS["missingUsageResponse"]) as server:
        response = asyncio.run(_adapter(server.base_url).complete(_request()))
    assert response.metadata["usageBasis"] == "unknown"
    assert response.metadata["gavioCostAssessment"]["reason"] == "provider-usage-unavailable"


def test_text_streaming_and_stream_usage_is_explicitly_estimated() -> None:
    with _Server(stream=True) as server:
        adapter = _adapter(server.base_url)

        async def collect() -> str:
            return "".join([chunk async for chunk in adapter.stream(_request())])

        content = asyncio.run(collect())
        assert server.body["stream"] is True
        assert server.auth == f"Bearer {TOKEN}"
    assert content == VECTORS["expectedStream"]["content"]
    streamed = adapter.build_stream_response(_request(), content, 0.0)
    assert streamed.metadata["usageBasis"] == VECTORS["expectedStream"]["usageBasis"]


def test_streaming_tools_are_rejected_before_dispatch() -> None:
    with _Server(stream=True) as server:
        adapter = _adapter(server.base_url)

        async def collect() -> None:
            _ = [chunk async for chunk in adapter.stream(_request(VECTORS["toolRequest"]))]

        with pytest.raises(ConfigurationError, match="streaming tool-call deltas"):
            asyncio.run(collect())
        assert server.dispatches == 0


def test_region_declarations_and_residency_fail_closed() -> None:
    with pytest.raises(ConfigurationError, match="base_url must not be empty"):
        MistralAdapter(api_key=TOKEN, base_url="   ")
    with pytest.raises(ConfigurationError, match="does not match"):
        MistralAdapter(api_key=TOKEN, region="eu", base_url="https://api.us.mistral.ai/v1")
    assert MistralAdapter(api_key=TOKEN).endpoint_regions == ()
    assert [
        region.to_dict() for region in MistralAdapter(api_key=TOKEN, region="eu").endpoint_regions
    ] == VECTORS["endpointCases"][1]["declaredRegions"]
    assert [
        region.to_dict() for region in MistralAdapter(api_key=TOKEN, region="us").endpoint_regions
    ] == VECTORS["endpointCases"][2]["declaredRegions"]
    assert (
        MistralAdapter(
            api_key=TOKEN, region="eu", base_url="http://127.0.0.1:8080/v1"
        ).endpoint_regions
        == ()
    )
    gateway = (
        Gateway.builder()
        .adapter(MistralAdapter(api_key=TOKEN))
        .model(VECTORS["request"]["model"])
        .build()
    )
    with pytest.raises(ResidencyPolicyBlockedError):
        asyncio.run(gateway.complete(VECTORS["request"]["messages"], residency="eu"))


def test_registration_configuration_and_http_error_mapping() -> None:
    assert build_adapter(Provider.MISTRAL).provider_name == "mistral"
    assert not asyncio.run(MistralAdapter(api_key="").health_check())
    with pytest.raises(ConfigurationError, match="MISTRAL_API_KEY"):
        asyncio.run(MistralAdapter(api_key="").complete(_request()))
    with _Server(status=429) as server:
        with pytest.raises(RateLimitError):
            asyncio.run(_adapter(server.base_url).complete(_request()))
    cancelled = CancellationToken()
    cancelled.cancel()
    with pytest.raises(ProviderCancelledError) as error:
        asyncio.run(MistralAdapter(api_key=TOKEN).complete(_request(cancellation_token=cancelled)))
    assert error.value.provider_dispatched is False


def test_configured_timeout_becomes_provider_unavailable() -> None:
    with _Server(delay_seconds=0.2) as server:
        adapter = MistralAdapter(api_key=TOKEN, base_url=server.base_url, timeout_seconds=0.05)
        with pytest.raises(ProviderUnavailableError):
            asyncio.run(adapter.complete(_request()))
