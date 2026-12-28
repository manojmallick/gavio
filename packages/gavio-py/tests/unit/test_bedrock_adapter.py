"""Offline shared-vector conformance for the AWS Bedrock Converse adapter."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from gavio import CancellationToken, Gateway, ProviderCancelledError, ProviderError
from gavio.exceptions import (
    ConfigurationError,
    ProviderUnavailableError,
    RateLimitError,
    ResidencyPolicyBlockedError,
    ServerError,
)
from gavio.providers import build_adapter, with_endpoint_regions
from gavio.providers.bedrock import BedrockAdapter, from_provider_response, to_provider_payload
from gavio.request import GavioRequest
from gavio.residency import evaluate_residency
from gavio.types import Provider

VECTOR_PATH = (
    Path(__file__).resolve().parents[4] / "test-vectors/provider-adapters/v4.1-fadp04-bedrock.json"
)
VECTORS = json.loads(VECTOR_PATH.read_text())
TOKEN = "fixture-bedrock-secret"


class _Server:
    def __init__(
        self,
        *,
        payload: dict[str, Any],
        status: int = 200,
        delay: float = 0.0,
        request_id: str = "bedrock-fixture-id",
    ) -> None:
        self.payload = payload
        self.status = status
        self.delay = delay
        self.request_id = request_id
        self.dispatches = 0
        self.path = ""
        self.auth = ""
        self.body: dict[str, Any] = {}
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                owner.dispatches += 1
                owner.path = self.path
                owner.auth = self.headers.get("Authorization", "")
                owner.body = json.loads(
                    self.rfile.read(int(self.headers.get("Content-Length", "0")))
                )
                if owner.delay:
                    time.sleep(owner.delay)
                body = json.dumps(owner.payload).encode()
                self.send_response(owner.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("x-amzn-requestid", owner.request_id)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:
                    pass

            def log_message(self, *_args: Any) -> None:
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}"

    def __enter__(self) -> _Server:
        self.thread.start()
        return self

    def __exit__(self, *_args: Any) -> None:
        self.server.shutdown()
        self.thread.join(timeout=1)
        self.server.server_close()


def _request(
    *, model: str | None = None, messages: list[dict[str, Any]] | None = None, **kwargs: Any
) -> GavioRequest:
    return GavioRequest(
        messages=messages or [{"role": "user", "content": "Hello"}],
        model=model or VECTORS["request"]["model"],
        provider=Provider.BEDROCK,
        **kwargs,
    )


def _adapter(base_url: str, *, timeout_seconds: float = 2.0) -> BedrockAdapter:
    return BedrockAdapter(
        bearer_token=TOKEN,
        region=VECTORS["request"]["region"],
        base_url=base_url,
        timeout_seconds=timeout_seconds,
    )


def test_shared_success_vector_and_request_id() -> None:
    payload = VECTORS["successResponse"]
    with _Server(payload=payload) as server:
        response = asyncio.run(_adapter(server.base_url).complete(_request()))
    assert response.content == VECTORS["expectedResponse"]["content"]
    assert response.finish_reason.value == VECTORS["expectedResponse"]["finishReason"]
    assert response.usage.prompt_tokens == VECTORS["expectedResponse"]["promptTokens"]
    assert response.usage.completion_tokens == VECTORS["expectedResponse"]["completionTokens"]
    assert response.metadata["usageBasis"] == "provider-reported"
    assert response.metadata["providerRequestId"] == "bedrock-fixture-id"
    assert server.auth == f"Bearer {TOKEN}"
    assert server.path.endswith("/converse")
    assert "%3A0" in server.path


def test_native_finish_reasons_match_shared_vectors() -> None:
    base = VECTORS["successResponse"]
    for case in VECTORS["finishReasonCases"]:
        assert (
            from_provider_response({**base, "stopReason": case["native"]}).finish_reason.value
            == case["expected"]
        )


def test_shared_request_vector_and_tool_round_trip() -> None:
    request_data = VECTORS["request"]
    request = _request(
        messages=request_data["messages"],
        options={
            "temperature": request_data["temperature"],
            "max_tokens": request_data["maxTokens"],
        },
    )
    assert to_provider_payload(request) == VECTORS["expectedRequest"]
    tool_data = VECTORS["toolRequest"]
    tool_request = _request(
        model=tool_data["model"],
        messages=tool_data["messages"],
        tools=tool_data["tools"],
        tool_choice=tool_data["toolChoice"],
    )
    assert to_provider_payload(tool_request) == VECTORS["expectedToolRequest"]
    completion = from_provider_response(VECTORS["toolResponse"])
    assert completion.content == VECTORS["expectedToolResponse"]["content"]
    assert [call.to_dict() for call in completion.tool_calls] == VECTORS["expectedToolResponse"][
        "toolCalls"
    ]
    assert completion.finish_reason.value == VECTORS["expectedToolResponse"]["finishReason"]


def test_missing_usage_is_unknown_and_never_reported_as_free() -> None:
    with _Server(payload=VECTORS["missingUsageResponse"]) as server:
        response = asyncio.run(_adapter(server.base_url).complete(_request()))
    assert response.metadata["usageBasis"] == "unknown"
    assert response.metadata["gavioCostAssessment"]["status"] == "unknown"
    assert response.metadata["gavioCostAssessment"]["amountUsd"] is None


def test_model_profile_residency_is_request_aware_and_fails_closed() -> None:
    for case in VECTORS["regionCases"]:
        adapter = BedrockAdapter(bearer_token=TOKEN, region=case["region"])
        regions = [
            region.to_dict()
            for region in adapter.endpoint_regions_for(_request(model=case["model"]))
        ]
        assert regions == case["endpointRegions"]
        assert (
            evaluate_residency("eu", adapter.endpoint_regions_for(_request(model=case["model"])))[
                "allowed"
            ]
            is case["euAllowed"]
        )
        assert (
            evaluate_residency(
                ["eu-west-1"], adapter.endpoint_regions_for(_request(model=case["model"]))
            )["allowed"]
            is case["exactEuWest1Allowed"]
        )
    wrapped = with_endpoint_regions(
        BedrockAdapter(bearer_token=TOKEN, region="eu-west-1"),
        [{"id": "eu-west-1", "jurisdiction": "eu"}],
    )
    global_request = _request(model="global.anthropic.claude-3-5-haiku-20241022-v1:0")
    assert wrapped.endpoint_regions_for(global_request) == ()


def test_custom_endpoint_and_mismatched_model_arn_are_unknown_or_rejected() -> None:
    custom_endpoint = BedrockAdapter(
        bearer_token=TOKEN, region="eu-west-1", base_url="http://proxy"
    )
    assert custom_endpoint.endpoint_regions_for(_request()) == ()

    with _Server(payload=VECTORS["successResponse"]) as server:
        direct_adapter = BedrockAdapter(
            bearer_token=TOKEN, region="eu-west-1", base_url=server.base_url
        )
        model_arn = "arn:aws:bedrock:us-east-1:123456789012:foundation-model/anthropic.claude-test"
        assert direct_adapter.endpoint_regions_for(_request(model=model_arn)) == ()
        with pytest.raises(ConfigurationError, match="does not match"):
            asyncio.run(direct_adapter.complete(_request(model=model_arn)))
        assert server.dispatches == 0


def test_gateway_blocks_global_profile_before_provider_dispatch() -> None:
    with _Server(payload=VECTORS["successResponse"]) as server:
        adapter = _adapter(server.base_url)
        gateway = (
            Gateway.builder()
            .adapter(adapter)
            .model("global.anthropic.claude-3-5-haiku-20241022-v1:0")
            .build()
        )
        with pytest.raises(ResidencyPolicyBlockedError):
            asyncio.run(gateway.complete([{"role": "user", "content": "Hello"}], residency="eu"))
        assert server.dispatches == 0


def test_registry_and_explicit_model_requirement(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AWS_BEARER_TOKEN_BEDROCK", raising=False)
    monkeypatch.delenv("AWS_REGION", raising=False)
    monkeypatch.delenv("AWS_DEFAULT_REGION", raising=False)
    assert build_adapter(Provider.BEDROCK).provider_name == "bedrock"
    with pytest.raises(ConfigurationError, match="explicit model"):
        Gateway.builder().provider(Provider.BEDROCK).build()
    with pytest.raises(ConfigurationError, match="AWS_BEARER_TOKEN_BEDROCK"):
        asyncio.run(BedrockAdapter(region="eu-west-1").complete(_request()))
    with pytest.raises(ConfigurationError, match="AWS region"):
        asyncio.run(BedrockAdapter(bearer_token=TOKEN).complete(_request()))


def test_unsupported_content_and_streaming_reject_before_dispatch() -> None:
    adapter = BedrockAdapter(bearer_token=TOKEN, region="eu-west-1")
    with pytest.raises(ConfigurationError, match="image inputs"):
        asyncio.run(adapter.complete(_request(images=[b"image"])))
    with pytest.raises(ConfigurationError, match="text message content only"):
        to_provider_payload(_request(messages=[{"role": "user", "content": [{"image": "..."}]}]))

    async def consume() -> None:
        async for _ in adapter.stream(_request()):
            pass

    with pytest.raises(ProviderError, match="does not support streaming"):
        asyncio.run(consume())


def test_prompt_management_arn_rejects_before_dispatch() -> None:
    model_arn = "arn:aws:bedrock:eu-west-1:123456789012:prompt/ABCDEFGHIJ:1"
    with pytest.raises(ConfigurationError, match="Prompt Management ARNs"):
        to_provider_payload(_request(model=model_arn))
    with _Server(payload=VECTORS["successResponse"]) as server:
        with pytest.raises(ConfigurationError, match="Prompt Management ARNs"):
            asyncio.run(_adapter(server.base_url).complete(_request(model=model_arn)))
        assert server.dispatches == 0


@pytest.mark.parametrize(
    "status,error_type",
    [
        (401, ProviderUnavailableError),
        (403, ProviderUnavailableError),
        (429, RateLimitError),
        (500, ServerError),
    ],
)
def test_status_mapping_does_not_expose_token_or_provider_body(
    status: int, error_type: type[ProviderError]
) -> None:
    with _Server(payload={"message": TOKEN}, status=status) as server:
        with pytest.raises(error_type) as caught:
            asyncio.run(_adapter(server.base_url).complete(_request()))
    assert TOKEN not in str(caught.value)
    assert caught.value.provider_request_id == "bedrock-fixture-id"


def test_timeout_and_cancellation_propagate_without_live_aws() -> None:
    with _Server(payload=VECTORS["successResponse"], delay=0.12) as server:
        with pytest.raises(ProviderUnavailableError, match="timed out"):
            asyncio.run(_adapter(server.base_url, timeout_seconds=0.02).complete(_request()))

    async def cancel_call(server: _Server) -> None:
        token = CancellationToken()
        task = asyncio.create_task(
            _adapter(server.base_url).complete(_request(cancellation_token=token))
        )
        await asyncio.to_thread(lambda: server_wait(server))
        token.cancel()
        with pytest.raises(ProviderCancelledError) as caught:
            await task
        assert caught.value.provider_dispatched is True

    with _Server(payload=VECTORS["successResponse"], delay=0.2) as server:
        asyncio.run(cancel_call(server))


def server_wait(server: _Server) -> None:
    deadline = time.monotonic() + 1
    while server.dispatches == 0 and time.monotonic() < deadline:
        time.sleep(0.005)
