"""Offline example of deterministic routing, budget filtering, and fallback."""

from __future__ import annotations

import asyncio
import json

from gavio import Gateway
from gavio.exceptions import RateLimitError
from gavio.inspector import InspectorConfig
from gavio.interceptors.reliability import PolicyRouter, RouteCandidate
from gavio.providers.base import ProviderAdapter
from gavio.request import GavioRequest
from gavio.residency import EndpointRegion
from gavio.response import GavioResponse
from gavio.types import TokenUsage


class FixtureAdapter(ProviderAdapter):
    def __init__(self, *, fails: bool = False) -> None:
        super().__init__()
        self.fails = fails

    @property
    def provider_name(self) -> str:
        return "openai"

    @property
    def endpoint_regions(self) -> tuple[EndpointRegion, ...]:
        return (EndpointRegion("eu-west-fixture", "eu"),)

    async def complete(self, request: GavioRequest) -> GavioResponse:
        if self.fails:
            raise RateLimitError("scripted 429 response", status_code=429)
        return GavioResponse(
            trace_id=request.trace_id,
            content="The backup route completed the scripted request.",
            model=request.model,
            provider=self.provider_name,
            model_version=request.model,
            usage=TokenUsage(prompt_tokens=21, completion_tokens=9),
            latency_ms=1,
            metadata={"usageBasis": "provider-reported"},
        )

    async def health_check(self) -> bool:
        return True


async def main() -> None:
    primary = FixtureAdapter(fails=True)
    backup = FixtureAdapter()
    expensive = FixtureAdapter()
    router = PolicyRouter(
        [
            RouteCandidate("backup", backup, "fixture-backup", frozenset({"chat"}), weight=1, priority=1, estimated_cost_usd=0.015),
            RouteCandidate("primary", primary, "fixture-primary", frozenset({"chat"}), weight=3, priority=5, estimated_cost_usd=0.010),
            RouteCandidate("expensive", expensive, "fixture-expensive", frozenset({"chat"}), weight=100, estimated_cost_usd=0.090),
        ],
        required_capabilities={"chat"},
        max_estimated_cost_usd=0.020,
        seed="example-v4.1",
        max_attempts_per_route=1,
    )
    gateway = (
        Gateway.builder()
        .adapter(primary)
        .model("fixture-primary")
        .use(router)
        .inspect(InspectorConfig(enabled=True, mode="metadata", start_server=False))
        .build()
    )
    events: list[dict] = []
    assert gateway.inspector is not None
    gateway.inspector.bus.subscribe(events.append)
    response = await gateway.complete(
        [{"role": "user", "content": "Route this scripted request."}],
        residency="eu",
        metadata={"routingKey": "route-demo"},
    )
    trace_end = next(event for event in events if event["type"] == "trace.end")
    print(json.dumps({
        "provider": response.provider,
        "model": response.model,
        "content": response.content,
        "retryCount": trace_end["data"].get("retryCount"),
        "routing": trace_end["data"].get("routing"),
        "providerAttempts": [
            event["data"].get("routing") for event in events if event["type"] == "provider.call.start"
        ],
    }, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
