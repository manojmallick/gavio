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
    ServerError,
)
from gavio.providers import TGIAdapter, VLLMAdapter, build_adapter
from gavio.providers.vllm_tgi import from_provider_response, to_provider_payload

VECTORS = json.loads(
    (
        Path(__file__).parents[4] / "test-vectors/provider-adapters/v4.1-fadp07-self-hosted.json"
    ).read_text()
)
TOKEN = "fixture-self-hosted-secret"


class _Server:
    def __init__(
        self,
        *,
        response: dict[str, Any] | None = None,
        status: int = 200,
        stream: bool = False,
        health_status: int = 200,
        delay_seconds: float = 0,
    ) -> None:
        self.response = response or VECTORS["successResponse"]
        self.status = status
        self.stream = stream
        self.health_status = health_status
        self.delay_seconds = delay_seconds
        self.path = ""
        self.auth = ""
        self.body: dict[str, Any] = {}
        self.dispatches = 0
        self.health_checks = 0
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
                self.send_header("x-request-id", "self-hosted-fixture-request")
                if owner.stream:
                    self.send_header("Content-Type", "text/event-stream")
                    body = (
                        "".join(
                            f"data: {json.dumps(event)}\n\n" for event in VECTORS["streamEvents"]
                        )
                        + "data: [DONE]\n\n"
                    )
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

            def do_GET(self) -> None:
                owner.health_checks += 1
                owner.path = self.path
                owner.auth = self.headers.get("Authorization", "")
                self.send_response(owner.health_status)
                self.end_headers()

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


def _request(
    vector: dict[str, Any] | None = None, provider: Provider = Provider.VLLM, **overrides: Any
) -> GavioRequest:
    source = vector or VECTORS["request"]
    return GavioRequest(
        messages=source["messages"],
        model=source["model"],
        provider=provider,
        options=source.get("options", {}),
        tools=source.get("tools"),
        tool_choice=source.get("toolChoice"),
        **overrides,
    )


def _adapter(engine: str, base_url: str | None = None, **kwargs: Any) -> VLLMAdapter | TGIAdapter:
    adapter_type = VLLMAdapter if engine == "vllm" else TGIAdapter
    kwargs.setdefault("api_key", TOKEN)
    return adapter_type(base_url=base_url, **kwargs)


@pytest.mark.parametrize("engine,provider", [("vllm", Provider.VLLM), ("tgi", Provider.TGI)])
def test_shared_request_response_and_tool_vectors(engine: str, provider: Provider) -> None:
    assert to_provider_payload(_request(provider=provider)) == VECTORS["expectedRequest"]
    tool_request = _request(VECTORS["toolRequest"], provider=provider)
    assert to_provider_payload(tool_request) == VECTORS["expectedToolRequest"]
    response = from_provider_response(VECTORS["successResponse"])
    expected = VECTORS["expectedResponse"]
    assert response.content == expected["content"]
    assert response.finish_reason.value == expected["finishReason"]
    assert response.usage.prompt_tokens == expected["promptTokens"]
    assert response.usage.completion_tokens == expected["completionTokens"]
    assert response.model_version == expected["modelVersion"]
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


@pytest.mark.parametrize("engine,provider", [("vllm", Provider.VLLM), ("tgi", Provider.TGI)])
def test_complete_http_auth_and_missing_usage_are_not_fabricated(
    engine: str, provider: Provider
) -> None:
    with _Server() as server:
        response = asyncio.run(
            _adapter(engine, server.base_url).complete(_request(provider=provider))
        )
    assert response.content == VECTORS["expectedResponse"]["content"]
    assert response.metadata["usageBasis"] == "provider-reported"
    assert response.metadata["providerRequestId"] == "self-hosted-fixture-request"
    assert response.metadata["providerStatusCode"] == 200
    assert server.path == "/v1/chat/completions"
    assert server.auth == f"Bearer {TOKEN}"

    with _Server(response=VECTORS["missingUsageResponse"]) as server:
        response = asyncio.run(
            _adapter(engine, server.base_url).complete(_request(provider=provider))
        )
    assert response.metadata["usageBasis"] == "unknown"
    assert response.metadata["gavioCostAssessment"]["reason"] == "provider-usage-unavailable"


@pytest.mark.parametrize("engine", ["vllm", "tgi"])
def test_local_server_can_run_without_key_and_health_is_a_real_http_check(engine: str) -> None:
    with _Server() as server:
        adapter = _adapter(engine, server.base_url, api_key="")
        assert asyncio.run(adapter.health_check()) is True
        assert server.path == "/health"
        assert server.auth == ""
        assert asyncio.run(adapter.complete(_request()))
        assert server.auth == ""
    with _Server(health_status=503) as server:
        assert asyncio.run(_adapter(engine, server.base_url).health_check()) is False
        assert server.health_checks == 1


@pytest.mark.parametrize("engine,provider", [("vllm", Provider.VLLM), ("tgi", Provider.TGI)])
def test_text_streaming_and_stream_tools_reject_before_dispatch(
    engine: str, provider: Provider
) -> None:
    with _Server(stream=True) as server:
        adapter = _adapter(engine, server.base_url)

        async def collect(request: GavioRequest) -> str:
            return "".join([chunk async for chunk in adapter.stream(request)])

        content = asyncio.run(collect(_request(provider=provider)))
        assert server.body["stream"] is True
        assert server.auth == f"Bearer {TOKEN}"
        assert content == VECTORS["expectedStream"]["content"]
        assert (
            adapter.build_stream_response(_request(provider=provider), content, 0.0).metadata[
                "usageBasis"
            ]
            == VECTORS["expectedStream"]["usageBasis"]
        )

        with pytest.raises(ConfigurationError, match="streaming tool-call deltas"):
            asyncio.run(collect(_request(VECTORS["toolRequest"], provider=provider)))
        assert server.dispatches == 1


@pytest.mark.parametrize("engine,provider", [("vllm", Provider.VLLM), ("tgi", Provider.TGI)])
def test_http_errors_timeout_and_pre_dispatch_cancellation(engine: str, provider: Provider) -> None:
    for status, error_type in [
        (401, ProviderUnavailableError),
        (429, RateLimitError),
        (500, ServerError),
    ]:
        with _Server(status=status) as server:
            with pytest.raises(error_type):
                asyncio.run(_adapter(engine, server.base_url).complete(_request(provider=provider)))
    with _Server(delay_seconds=0.2) as server:
        with pytest.raises(ProviderUnavailableError):
            asyncio.run(
                _adapter(engine, server.base_url, timeout_seconds=0.05).complete(
                    _request(provider=provider)
                )
            )
    token = CancellationToken()
    token.cancel()
    with _Server() as server:
        with pytest.raises(ProviderCancelledError) as error:
            asyncio.run(
                _adapter(engine, server.base_url).complete(
                    _request(provider=provider, cancellation_token=token)
                )
            )
        assert error.value.provider_dispatched is False
        assert server.dispatches == 0


@pytest.mark.parametrize("engine,adapter_type", [("vllm", VLLMAdapter), ("tgi", TGIAdapter)])
def test_region_declarations_are_operator_owned_and_url_is_not_geography(
    engine: str, adapter_type: type[VLLMAdapter] | type[TGIAdapter]
) -> None:
    assert adapter_type(api_key="").endpoint_regions == ()
    declared = adapter_type(
        api_key="",
        base_url="https://llm.internal.example/v1",
        endpoint_regions=[{"id": "corp:eu-west-1", "jurisdiction": "eu"}],
    )
    assert [region.to_dict() for region in declared.endpoint_regions] == VECTORS["endpointCases"][
        1
    ]["declaredRegions"]
    assert adapter_type(api_key="", base_url="http://127.0.0.1:8080/v1").endpoint_regions == ()
    with pytest.raises(ConfigurationError, match="base_url must not be empty"):
        adapter_type(api_key="", base_url=" ")
    with pytest.raises(ConfigurationError, match="positive finite"):
        adapter_type(api_key="", timeout_seconds=0)
    assert build_adapter(Provider(engine)).provider_name == engine
