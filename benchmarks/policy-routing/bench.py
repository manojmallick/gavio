"""Local synthetic policy-router benchmark for Python."""

from __future__ import annotations

import asyncio
import json
import os
import platform
import statistics
import time

from gavio.context import InterceptorContext
from gavio.exceptions import RateLimitError
from gavio.interceptors.reliability import PolicyRouter, RouteCandidate
from gavio.providers.base import ProviderAdapter
from gavio.request import GavioRequest
from gavio.residency import EndpointRegion
from gavio.response import GavioResponse
from gavio.types import Provider, TokenUsage


class FixtureAdapter(ProviderAdapter):
    def __init__(self, *, fails: bool = False) -> None:
        super().__init__()
        self.fails = fails
        self.calls = 0

    @property
    def provider_name(self) -> str:
        return "mock"

    @property
    def endpoint_regions(self) -> tuple[EndpointRegion, ...]:
        return (EndpointRegion("eu-west-fixture", "eu"),)

    async def complete(self, request: GavioRequest) -> GavioResponse:
        self.calls += 1
        if self.fails:
            raise RateLimitError("scripted 429", status_code=429)
        return GavioResponse(
            trace_id=request.trace_id,
            content="ok",
            model=request.model,
            provider=self.provider_name,
            usage=TokenUsage(1, 1),
        )

    async def health_check(self) -> bool:
        return True


def build_router(primary_fails: bool, max_operations: int) -> tuple[PolicyRouter, FixtureAdapter, FixtureAdapter]:
    primary = FixtureAdapter(fails=primary_fails)
    backup = FixtureAdapter()
    expensive = FixtureAdapter()
    router = PolicyRouter(
        [
            RouteCandidate("backup", backup, "fixture-backup", frozenset({"chat"}), 1, 1, 0.015),
            RouteCandidate("primary", primary, "fixture-primary", frozenset({"chat"}), 3, 5, 0.010),
            RouteCandidate("expensive", expensive, "fixture-expensive", frozenset({"chat"}), 100, 10, 0.090),
        ],
        required_capabilities={"chat"},
        max_estimated_cost_usd=0.020,
        seed="example-v4.1",
        max_attempts_per_route=1,
        circuit_failure_threshold=max_operations + 1,
    )
    return router, primary, backup


def percentile(samples: list[int], fraction: float) -> int:
    return samples[min(len(samples) - 1, int((len(samples) - 1) * fraction))]


async def measure(primary_fails: bool, iterations: int, warmup: int) -> dict[str, object]:
    router, primary, backup = build_router(primary_fails, iterations + warmup)
    request = GavioRequest(
        messages=[{"role": "user", "content": "fixture"}],
        provider=Provider.MOCK,
        model="fixture-primary",
        trace_id="policy-routing-benchmark",
        residency="eu",
        metadata={"routingKey": "route-demo"},
    )

    async def dispatch(req: GavioRequest, ctx: InterceptorContext) -> GavioResponse:
        adapter = ctx.state["gavio:active-provider-adapter"]
        return await adapter.complete(req)

    async def once() -> tuple[InterceptorContext, GavioResponse]:
        ctx = InterceptorContext.from_request(request)
        response = await router.around(request, ctx, lambda req: dispatch(req, ctx))
        return ctx, response

    for _ in range(warmup):
        await once()
    samples: list[int] = []
    last_ctx: InterceptorContext | None = None
    started_all = time.perf_counter_ns()
    for _ in range(iterations):
        started = time.perf_counter_ns()
        last_ctx, _ = await once()
        samples.append(time.perf_counter_ns() - started)
    total_ns = time.perf_counter_ns() - started_all
    samples.sort()
    assert last_ctx is not None
    decision = last_ctx.state["gavio:routing-decision"]
    return {
        "case": "rate-limit-fallback" if primary_fails else "weighted-primary-success",
        "iterations": iterations,
        "p50Us": round(percentile(samples, 0.50) / 1000, 3),
        "p95Us": round(percentile(samples, 0.95) / 1000, 3),
        "meanUs": round(statistics.fmean(samples) / 1000, 3),
        "requestsPerSecond": round(iterations / (total_ns / 1e9), 2),
        "selectedRoute": decision["selectedRoute"],
        "attemptsPerRequest": len(decision["attempts"]),
        "retryCountPerRequest": last_ctx.retry_count,
        "excludedRoutes": decision["excludedRoutes"],
        "adapterCalls": {"primary": primary.calls, "backup": backup.calls},
    }


async def main() -> None:
    iterations = max(100, int(os.environ.get("POLICY_ROUTING_ITERATIONS", "5000")))
    warmup = 500
    results = [await measure(False, iterations, warmup), await measure(True, iterations, warmup)]
    print(json.dumps({
        "benchmark": "gavio-policy-routing-local-v1",
        "sdk": "python",
        "python": platform.python_version(),
        "platform": platform.platform(),
        "warmup": warmup,
        "seed": "example-v4.1",
        "requestKey": "route-demo",
        "results": results,
    }, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
