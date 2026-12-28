"""Deterministic policy routing with governed retries and fallback."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from math import isfinite
from typing import Any

from ...context import InterceptorContext
from ...exceptions import (
    ConfigurationError,
    ProviderError,
    ProviderUnavailableError,
    RateLimitError,
    ServerError,
)
from ...exceptions import (
    TimeoutError as GavioTimeoutError,
)
from ...providers import ProviderAdapter
from ...request import GavioRequest
from ...residency import evaluate_residency
from ...response import GavioResponse
from ...types import Provider
from .policy import ExecutorPolicy

ACTIVE_ADAPTER_KEY = "gavio:active-provider-adapter"
ROUTING_DECISION_KEY = "gavio:routing-decision"


@dataclass(frozen=True)
class RouteCandidate:
    """One provider/model option that may be selected by :class:`PolicyRouter`."""

    route_id: str
    adapter: ProviderAdapter
    model: str
    capabilities: frozenset[str] = field(default_factory=frozenset)
    weight: int = 1
    priority: int = 100
    estimated_cost_usd: float | None = None

    def __post_init__(self) -> None:
        if not self.route_id or not self.route_id.strip():
            raise ValueError("route_id must be a non-empty string")
        if not self.model or not self.model.strip():
            raise ValueError("route model must be a non-empty string")
        if isinstance(self.weight, bool) or not isinstance(self.weight, int) or self.weight < 1:
            raise ValueError("route weight must be a positive integer")
        if self.estimated_cost_usd is not None and (
            not isfinite(self.estimated_cost_usd) or self.estimated_cost_usd < 0
        ):
            raise ValueError("estimated_cost_usd must be finite and non-negative")
        object.__setattr__(self, "capabilities", frozenset(self.capabilities))


@dataclass
class _Circuit:
    failures: int = 0
    opened_at: float | None = None


def fnv1a32(value: str) -> int:
    """Return the FNV-1a 32-bit hash used by the shared routing vectors."""
    result = 0x811C9DC5
    for byte in value.encode("utf-8"):
        result = ((result ^ byte) * 0x01000193) & 0xFFFFFFFF
    return result


def weighted_route_index(
    seed: str, request_key: str, candidates: Iterable[RouteCandidate]
) -> tuple[int, int, int]:
    """Return ``(hash, bucket, selected index)`` after sorting route ids."""
    ordered = sorted(candidates, key=lambda candidate: candidate.route_id)
    total = sum(candidate.weight for candidate in ordered)
    if not ordered or total < 1:
        raise ValueError("weighted route selection requires at least one candidate")
    value = fnv1a32(f"{seed}\0{request_key}")
    bucket = value % total
    offset = 0
    for index, candidate in enumerate(ordered):
        offset += candidate.weight
        if bucket < offset:
            return value, bucket, index
    raise AssertionError("weighted route bucket fell outside the candidate weights")


class PolicyRouter(ExecutorPolicy):
    """Select a compatible provider and run retries/fallback through the gateway executor.

    Cost limits are based on caller-supplied estimates. They are route-selection
    constraints and do not reserve, meter, or guarantee provider billing.
    """

    def __init__(
        self,
        candidates: list[RouteCandidate],
        *,
        required_capabilities: Iterable[str] = (),
        max_estimated_cost_usd: float | None = None,
        seed: str = "gavio-route-v1",
        max_attempts_per_route: int = 1,
        circuit_failure_threshold: int = 3,
        circuit_reset_after_ms: int = 30_000,
    ) -> None:
        if not candidates:
            raise ValueError("PolicyRouter requires at least one route candidate")
        ids = [candidate.route_id for candidate in candidates]
        if len(set(ids)) != len(ids):
            raise ValueError("route_id values must be unique")
        if max_estimated_cost_usd is not None and (
            not isfinite(max_estimated_cost_usd) or max_estimated_cost_usd < 0
        ):
            raise ValueError("max_estimated_cost_usd must be finite and non-negative")
        if max_attempts_per_route < 1:
            raise ValueError("max_attempts_per_route must be >= 1")
        if circuit_failure_threshold < 1:
            raise ValueError("circuit_failure_threshold must be >= 1")
        if circuit_reset_after_ms < 1:
            raise ValueError("circuit_reset_after_ms must be >= 1")
        self.candidates = tuple(candidates)
        self.required_capabilities = frozenset(required_capabilities)
        self.max_estimated_cost_usd = max_estimated_cost_usd
        self.seed = seed
        self.max_attempts_per_route = max_attempts_per_route
        self.circuit_failure_threshold = circuit_failure_threshold
        self.circuit_reset_after_ms = circuit_reset_after_ms
        self._circuits: dict[str, _Circuit] = {}
        self._circuit_lock = threading.Lock()

    @property
    def name(self) -> str:
        return "policy_router"

    async def around(
        self,
        request: GavioRequest,
        ctx: InterceptorContext,
        call_next,
    ) -> GavioResponse:
        ctx.mark_fired(self.name)
        if request.metadata.get("call_type") == "embedding":
            return await call_next(request)

        required = set(self.required_capabilities)
        if request.tools:
            required.add("tools")
        eligible: list[RouteCandidate] = []
        excluded: list[dict[str, str]] = []
        for candidate in self.candidates:
            missing = sorted(required - candidate.capabilities)
            if missing:
                excluded.append(
                    {
                        "routeId": candidate.route_id,
                        "reason": "missing_capability:" + ",".join(missing),
                    }
                )
                continue
            regions = candidate.adapter.endpoint_regions_for(request)
            residency = evaluate_residency(request.residency, regions)
            if residency is not None and not residency["allowed"]:
                excluded.append({"routeId": candidate.route_id, "reason": "residency"})
                continue
            if self.max_estimated_cost_usd is not None:
                estimate = candidate.estimated_cost_usd
                if estimate is None:
                    excluded.append(
                        {"routeId": candidate.route_id, "reason": "estimated_cost_unknown"}
                    )
                    continue
                if estimate > self.max_estimated_cost_usd:
                    excluded.append(
                        {"routeId": candidate.route_id, "reason": "estimated_cost_over_limit"}
                    )
                    continue
            if self._circuit_is_open(candidate.route_id):
                excluded.append({"routeId": candidate.route_id, "reason": "circuit_open"})
                continue
            eligible.append(candidate)

        if not eligible:
            ctx.inspect("routing", {"status": "no_eligible_route", "excludedRoutes": excluded})
            raise ConfigurationError(
                "PolicyRouter has no route satisfying capability, residency, budget, "
                "and circuit constraints"
            )

        configured_key = request.metadata.get("routingKey")
        request_key = (
            configured_key.strip()
            if isinstance(configured_key, str) and configured_key.strip()
            else request.trace_id
        )
        hash_value, bucket, primary_index = weighted_route_index(self.seed, request_key, eligible)
        ordered = sorted(eligible, key=lambda candidate: candidate.route_id)
        primary = ordered[primary_index]
        fallback_order = [primary] + sorted(
            (candidate for candidate in eligible if candidate.route_id != primary.route_id),
            key=lambda candidate: (candidate.priority, candidate.route_id),
        )
        decision: dict[str, Any] = {
            "status": "selected",
            "algorithm": "fnv1a32-weighted-v1",
            "selectedRoute": primary.route_id,
            "selectedProvider": primary.adapter.provider_name,
            "selectedModel": primary.model,
            "selectionReason": "weighted_hash_bucket",
            "requestKeyHash": f"{hash_value:08x}",
            "bucket": bucket,
            "totalWeight": sum(candidate.weight for candidate in eligible),
            "eligibleRoutes": [candidate.route_id for candidate in ordered],
            "excludedRoutes": excluded,
            "fallbackOrder": [candidate.route_id for candidate in fallback_order],
            "attempts": [],
        }
        ctx.state[ROUTING_DECISION_KEY] = decision
        ctx.inspect("routing", decision)

        last_error: Exception | None = None
        for candidate_index, candidate in enumerate(fallback_order):
            for attempt in range(1, self.max_attempts_per_route + 1):
                rerouted = request.copy_with_messages(request.messages)
                rerouted.provider = Provider.coerce(candidate.adapter.provider_name)
                rerouted.model = candidate.model
                ctx.state[ACTIVE_ADAPTER_KEY] = candidate.adapter
                ctx.state["gavio:routing-route"] = candidate.route_id
                decision["attempts"].append({"routeId": candidate.route_id, "attempt": attempt})
                try:
                    response = await call_next(rerouted)
                    self._record_success(candidate.route_id)
                    return response
                except Exception as error:  # noqa: BLE001 - routed provider failures are classified below
                    if not _is_retryable(error):
                        raise
                    last_error = error
                    self._record_failure(candidate.route_id)
                    retrying_same_route = (
                        attempt < self.max_attempts_per_route
                        and not self._circuit_is_open(candidate.route_id)
                    )
                    retrying_fallback = not retrying_same_route and any(
                        not self._circuit_is_open(next_candidate.route_id)
                        for next_candidate in fallback_order[candidate_index + 1 :]
                    )
                    retrying = retrying_same_route or retrying_fallback
                    if retrying:
                        ctx.retry_count += 1
                    ctx.record_retry_cause(
                        {
                            "attempt": attempt,
                            "errorType": type(error).__name__,
                            "retrying": retrying,
                            "routeId": candidate.route_id,
                        }
                    )
                    if self._circuit_is_open(candidate.route_id):
                        break
        assert last_error is not None
        raise last_error

    def _circuit_is_open(self, route_id: str) -> bool:
        now = time.monotonic()
        with self._circuit_lock:
            circuit = self._circuits.get(route_id)
            if circuit is None or circuit.opened_at is None:
                return False
            if now - circuit.opened_at >= self.circuit_reset_after_ms / 1000:
                circuit.opened_at = None
                circuit.failures = 0
                return False
            return True

    def _record_failure(self, route_id: str) -> None:
        with self._circuit_lock:
            circuit = self._circuits.setdefault(route_id, _Circuit())
            circuit.failures += 1
            if circuit.failures >= self.circuit_failure_threshold:
                circuit.opened_at = time.monotonic()

    def _record_success(self, route_id: str) -> None:
        with self._circuit_lock:
            self._circuits[route_id] = _Circuit()


def _is_retryable(error: Exception) -> bool:
    if isinstance(
        error, (GavioTimeoutError, RateLimitError, ServerError, ProviderUnavailableError)
    ):
        return True
    if not isinstance(error, ProviderError):
        return False
    status = error.status_code
    return status == 429 or (status is not None and 500 <= status <= 599)


__all__ = ["PolicyRouter", "RouteCandidate", "fnv1a32", "weighted_route_index"]
