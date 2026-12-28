from __future__ import annotations

import json
from pathlib import Path

import pytest

from gavio.exceptions import (
    ConfigurationError,
    ProviderError,
    RateLimitError,
    ServerError,
    TimeoutError,
)
from gavio.gateway import Gateway
from gavio.interceptors.reliability import PolicyRouter, RouteCandidate, weighted_route_index
from gavio.providers.base import ProviderAdapter
from gavio.request import GavioRequest
from gavio.residency import EndpointRegion
from gavio.response import GavioResponse
from gavio.types import Provider, TokenUsage

ROOT = Path(__file__).resolve().parents[4]


class RouteAdapter(ProviderAdapter):
    def __init__(self, name: str, *, regions=(), failure: Exception | None = None):
        super().__init__()
        self._name = name
        self._regions = tuple(regions)
        self.failure = failure
        self.calls: list[str] = []

    @property
    def provider_name(self) -> str:
        return self._name

    @property
    def endpoint_regions(self):
        return self._regions

    async def complete(self, request: GavioRequest) -> GavioResponse:
        self.calls.append(request.model)
        if self.failure is not None:
            raise self.failure
        return GavioResponse(
            trace_id=request.trace_id,
            content=f"{self._name}:{request.model}",
            model=request.model,
            provider=self._name,
            model_version=request.model,
            usage=TokenUsage(prompt_tokens=1, completion_tokens=1),
            latency_ms=1,
        )

    async def health_check(self) -> bool:
        return True


async def execute_request(gateway: Gateway, request: GavioRequest):
    ctx = gateway._context_for_request(request)
    return await gateway._chain.execute(request, ctx, gateway._build_executor(ctx)), ctx


def test_shared_weighted_routing_vectors_match_all_sdk_contract() -> None:
    vectors = json.loads((ROOT / "test-vectors/routing/v4.1-policy-routing.json").read_text())
    for case in vectors["cases"]:
        candidates = [
            RouteCandidate(
                route["routeId"], RouteAdapter("mock"), "fixture", weight=route["weight"]
            )
            for route in case["routes"]
        ]
        hash_value, bucket, index = weighted_route_index(
            case["seed"], case["requestKey"], candidates
        )
        ordered = sorted(candidates, key=lambda route: route.route_id)
        assert f"{hash_value:08x}" == case["expectedHash"]
        assert bucket == case["expectedBucket"]
        assert ordered[index].route_id == case["expectedRoute"]


@pytest.mark.asyncio
async def test_router_selects_weighted_candidate_and_gateway_dispatches_that_adapter() -> None:
    primary = RouteAdapter("mock")
    secondary = RouteAdapter("mock")
    router = PolicyRouter(
        [
            RouteCandidate("a", primary, "model-a", weight=1),
            RouteCandidate("b", secondary, "model-b", weight=1),
        ],
        seed="selection-test",
    )
    request = GavioRequest(
        messages=[{"role": "user", "content": "hello"}],
        model="initial",
        provider=Provider.MOCK,
        trace_id="trace-001",
    )
    response, ctx = await execute_request(Gateway(primary, "initial", [router]), request)
    assert response.content in {"mock:model-a", "mock:model-b"}
    assert len(primary.calls) + len(secondary.calls) == 1
    assert primary.calls or secondary.calls
    assert ctx.state["gavio:routing-decision"]["selectionReason"] == "weighted_hash_bucket"


@pytest.mark.asyncio
async def test_router_applies_tool_budget_and_residency_constraints_before_dispatch() -> None:
    eu = RouteAdapter("mock", regions=(EndpointRegion(id="eu-west", jurisdiction="eu"),))
    us = RouteAdapter("mock", regions=(EndpointRegion(id="us-east", jurisdiction="us"),))
    router = PolicyRouter(
        [
            RouteCandidate(
                "eu-tools", eu, "eu-model", frozenset({"tools"}), 1, estimated_cost_usd=0.01
            ),
            RouteCandidate(
                "us-tools", us, "us-model", frozenset({"tools"}), 100, estimated_cost_usd=0.02
            ),
            RouteCandidate(
                "eu-cheap-no-tools",
                RouteAdapter("mock"),
                "cheap",
                frozenset(),
                50,
                estimated_cost_usd=0.001,
            ),
        ],
        max_estimated_cost_usd=0.015,
    )
    request = GavioRequest(
        messages=[{"role": "user", "content": "hello"}],
        model="initial",
        provider=Provider.MOCK,
        residency="eu",
        tools=[{"name": "lookup"}],
        trace_id="trace-allowed",
    )
    response, ctx = await execute_request(Gateway(us, "initial", [router]), request)
    assert response.content.endswith("eu-model")
    assert eu.calls == ["eu-model"]
    assert not us.calls
    assert ctx.state["gavio:routing-decision"]["excludedRoutes"] == [
        {"routeId": "us-tools", "reason": "residency"},
        {"routeId": "eu-cheap-no-tools", "reason": "missing_capability:tools"},
    ]


@pytest.mark.asyncio
async def test_router_retries_transient_failures_then_falls_back_in_priority_order() -> None:
    primary = RouteAdapter("mock", failure=RateLimitError("limited", status_code=429))
    fallback = RouteAdapter("mock")
    router = PolicyRouter(
        [
            RouteCandidate("a-primary", primary, "p", priority=5),
            RouteCandidate("z-fallback", fallback, "f", priority=1),
        ],
        seed="retry-test",
        max_attempts_per_route=2,
    )
    request = GavioRequest(
        messages=[{"role": "user", "content": "hello"}],
        model="initial",
        provider=Provider.MOCK,
        trace_id="trace-retry",
    )
    response, ctx = await execute_request(Gateway(primary, "initial", [router]), request)
    assert response.content == "mock:f"
    assert len(primary.calls) == 2
    assert len(fallback.calls) == 1
    assert ctx.retry_count == 2
    assert [cause["retrying"] for cause in ctx.retry_causes] == [True, True]
    assert [attempt["routeId"] for attempt in ctx.state["gavio:routing-decision"]["attempts"]] == [
        "a-primary",
        "a-primary",
        "z-fallback",
    ]


@pytest.mark.parametrize(
    "failure", [TimeoutError("timed out"), ServerError("server error", status_code=503)]
)
@pytest.mark.asyncio
async def test_router_falls_back_after_timeout_and_server_failures(failure: Exception) -> None:
    primary = RouteAdapter("mock", failure=failure)
    fallback = RouteAdapter("mock")
    router = PolicyRouter(
        [RouteCandidate("a-primary", primary, "p"), RouteCandidate("z-fallback", fallback, "f")],
        seed="retry-test",
    )
    request = GavioRequest(
        messages=[{"role": "user", "content": "hello"}],
        model="initial",
        provider=Provider.MOCK,
        trace_id="trace-retry",
    )
    response, ctx = await execute_request(Gateway(primary, "initial", [router]), request)
    assert response.content == "mock:f"
    assert ctx.retry_count == 1
    assert ctx.retry_causes[0]["retrying"] is True


@pytest.mark.asyncio
async def test_router_never_falls_back_after_authentication_failure() -> None:
    primary = RouteAdapter("mock", failure=ProviderError("unauthorized", status_code=401))
    fallback = RouteAdapter("mock")
    router = PolicyRouter(
        [RouteCandidate("a-primary", primary, "p"), RouteCandidate("z-fallback", fallback, "f")],
        seed="auth-test",
    )
    request = GavioRequest(
        messages=[{"role": "user", "content": "hello"}],
        model="initial",
        provider=Provider.MOCK,
        trace_id="trace-auth",
    )
    with pytest.raises(ProviderError):
        await execute_request(Gateway(primary, "initial", [router]), request)
    assert len(primary.calls) == 1
    assert not fallback.calls


@pytest.mark.asyncio
async def test_router_opens_a_per_route_circuit_after_the_configured_failures() -> None:
    primary = RouteAdapter("mock", failure=RateLimitError("limited", status_code=429))
    fallback = RouteAdapter("mock")
    router = PolicyRouter(
        [RouteCandidate("a-primary", primary, "p"), RouteCandidate("z-fallback", fallback, "f")],
        seed="retry-test",
        circuit_failure_threshold=1,
    )
    gateway = Gateway(primary, "initial", [router])
    first = GavioRequest(
        messages=[{"role": "user", "content": "hello"}],
        model="initial",
        provider=Provider.MOCK,
        trace_id="trace-retry",
    )
    await execute_request(gateway, first)
    second = GavioRequest(
        messages=[{"role": "user", "content": "hello"}],
        model="initial",
        provider=Provider.MOCK,
        trace_id="trace-retry",
    )
    _, ctx = await execute_request(gateway, second)
    assert primary.calls == ["p"]
    assert fallback.calls == ["f", "f"]
    assert {"routeId": "a-primary", "reason": "circuit_open"} in ctx.state[
        "gavio:routing-decision"
    ]["excludedRoutes"]


@pytest.mark.asyncio
async def test_router_fails_closed_when_no_candidate_satisfies_estimated_budget() -> None:
    adapter = RouteAdapter("mock")
    router = PolicyRouter(
        [RouteCandidate("unknown", adapter, "m")],
        max_estimated_cost_usd=0.01,
    )
    gateway = Gateway(adapter, "m", [router])
    request = GavioRequest(
        messages=[{"role": "user", "content": "hello"}], model="m", provider=Provider.MOCK
    )
    with pytest.raises(ConfigurationError, match="no route satisfying"):
        await execute_request(gateway, request)
    assert not adapter.calls
