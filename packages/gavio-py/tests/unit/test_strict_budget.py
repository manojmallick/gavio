from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Barrier

import pytest

from gavio import Gateway
from gavio.context import InterceptorContext
from gavio.exceptions import BudgetExceededError
from gavio.interceptors.executor import ExecutorPolicy
from gavio.interceptors.governance import (
    FileStrictBudgetStore,
    InMemoryStrictBudgetStore,
    StrictBudgetAdmission,
    StrictBudgetLimit,
    StrictBudgetPolicy,
)
from gavio.providers.mock import MockProvider
from gavio.request import GavioRequest
from gavio.response import GavioResponse

LIMITS = (StrictBudgetLimit("tenant:acme", "1.000000000000"),)


def test_serial_reference_matches_100_schedules_at_each_worker_count() -> None:
    schedules = 0
    reserved_by_admissions = (
        "0.000000000000",
        "0.300000000000",
        "0.600000000000",
        "0.900000000000",
    )
    settled_by_admissions = (
        "0.000000000000",
        "0.200000000000",
        "0.400000000000",
        "0.600000000000",
    )
    for workers in (1, 8, 32):
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for schedule in range(100):
                store = InMemoryStrictBudgetStore()
                barrier = Barrier(workers)

                def reserve(
                    index: int,
                    worker_count: int = workers,
                    schedule_index: int = schedule,
                    barrier_ref: Barrier = barrier,
                    store_ref: InMemoryStrictBudgetStore = store,
                ):
                    barrier_ref.wait()
                    reservation_id = f"w{worker_count}-s{schedule_index}-a{index}"
                    return reservation_id, store_ref.reserve(reservation_id, LIMITS, "0.30")

                results = list(pool.map(reserve, range(workers)))
                admitted = [
                    (reservation_id, result)
                    for reservation_id, result in results
                    if result.accepted
                ]
                expected_admitted = min(workers, 3)
                assert len(admitted) == expected_admitted
                assert (
                    store.totals("tenant:acme").reserved_usd
                    == reserved_by_admissions[expected_admitted]
                )
                for reservation_id, _result in admitted:
                    store.settle(reservation_id, "0.20")
                assert (
                    store.totals("tenant:acme").settled_usd
                    == settled_by_admissions[expected_admitted]
                )
                assert store.reserve(f"post-settle-{workers}-{schedule}", LIMITS, "0.30").accepted
                schedules += 1
    assert schedules == 300


def _request(trace_id: str = "trace-1") -> GavioRequest:
    return GavioRequest(
        messages=[{"role": "user", "content": "synthetic request"}],
        model="mock",
        provider="mock",
        trace_id=trace_id,
    )


def _response(trace_id: str = "trace-1") -> GavioResponse:
    return GavioResponse(trace_id=trace_id, content="ok", model="mock", provider="mock")


def _admission(upper_bound: str = "0.300000000000") -> StrictBudgetAdmission:
    return StrictBudgetAdmission(LIMITS, upper_bound)


def test_eight_concurrent_reservations_admit_only_three_and_settlement_releases_holds() -> None:
    store = InMemoryStrictBudgetStore()
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(
            pool.map(
                lambda index: store.reserve(f"attempt-{index}", LIMITS, "0.300000000000"),
                range(8),
            )
        )
    assert sum(result.accepted for result in results) == 3
    assert store.totals("tenant:acme").reserved_usd == "0.900000000000"
    for index in range(3):
        store.settle(f"attempt-{index}", "0.200000000000")
    assert store.totals("tenant:acme") == type(store.totals("tenant:acme"))(
        "0.600000000000", "0.000000000000"
    )
    assert store.reserve("attempt-8", LIMITS, "0.300000000000").accepted


def test_boundary_multiscope_atomicity_overage_and_replays() -> None:
    store = InMemoryStrictBudgetStore()
    assert store.reserve("at-boundary", (StrictBudgetLimit("global", "0.30"),), "0.30").accepted
    over = store.reserve("over-boundary", (StrictBudgetLimit("global", "0.30"),), "0.000000000001")
    assert (over.accepted, over.reason, over.scope) == (False, "cap_exceeded", "global")

    multi = (
        StrictBudgetLimit("tenant:acme", "0.50"),
        StrictBudgetLimit("feature:search", "0.30"),
    )
    assert store.reserve("multi-1", multi, "0.30").accepted
    denied = store.reserve("multi-2", multi, "0.01")
    assert (denied.accepted, denied.scope) == (False, "feature:search")
    assert store.totals("tenant:acme").reserved_usd == "0.300000000000"
    breach = store.settle("multi-1", "0.35")
    assert (breach.status, breach.overage_usd) == ("breached", "0.050000000000")
    assert store.totals("feature:search").settled_usd == "0.350000000000"
    assert store.reserve("multi-1", multi, "0.30").reason == "reservation_id_reused"
    assert store.settle("multi-1", "0.35").replayed
    with pytest.raises(ValueError, match="conflicting settlement"):
        store.settle("multi-1", "0.36")


def test_file_store_recovers_holds_and_settlements_across_instances(tmp_path: Path) -> None:
    path = tmp_path / "budget.journal"
    first = FileStrictBudgetStore(path)
    assert first.reserve("restart-hold", LIMITS, "0.30").accepted
    assert first.reserve("restart-denied", LIMITS, "0.80").reason == "cap_exceeded"
    assert first.reserve("restart-release", LIMITS, "0.10").accepted
    assert first.release("restart-release")

    after_restart = FileStrictBudgetStore(path)
    assert after_restart.totals("tenant:acme").reserved_usd == "0.300000000000"
    assert after_restart.reservation("restart-hold").status == "reserved"
    assert after_restart.reservation("restart-denied").status == "denied"
    assert after_restart.reservation("restart-release").status == "released"
    assert FileStrictBudgetStore(path).settle("restart-hold", "0.20").status == "settled"
    assert FileStrictBudgetStore(path).settle("restart-hold", "0.20").replayed
    assert (
        FileStrictBudgetStore(path).reserve("restart-hold", LIMITS, "0.30").reason
        == "reservation_id_reused"
    )
    assert FileStrictBudgetStore(path).totals("tenant:acme").settled_usd == "0.200000000000"


def test_file_store_matches_shared_sdk_format_and_repairs_partial_tail(tmp_path: Path) -> None:
    path = tmp_path / "budget.journal"
    store = FileStrictBudgetStore(path)
    assert store.reserve("fixture-1", LIMITS, "0.30").accepted
    store.settle("fixture-1", "0.20")
    expected = (
        "GAVIO-STRICT-BUDGET\t1\treserved\tZml4dHVyZS0x\t0.300000000000\t-\t-\t1\tdGVuYW50OmFjbWU\t1.000000000000\n"
        "GAVIO-STRICT-BUDGET\t1\tsettled\tZml4dHVyZS0x\t0.300000000000\t0.200000000000\t-\t1\tdGVuYW50OmFjbWU\t1.000000000000\n"
    )
    assert path.read_text(encoding="utf-8") == expected
    with path.open("ab") as journal:
        journal.write(b"unfinished-record")
    assert FileStrictBudgetStore(path).totals("tenant:acme").settled_usd == "0.200000000000"
    assert path.read_text(encoding="utf-8") == expected


def test_file_store_keeps_denied_multiscope_reservations_atomic(tmp_path: Path) -> None:
    path = tmp_path / "multi-scope.journal"
    store = FileStrictBudgetStore(path)
    assert store.reserve(
        "feature-occupant", (StrictBudgetLimit("feature", "0.80"),), "0.80"
    ).accepted
    result = store.reserve(
        "multi-denied",
        (
            StrictBudgetLimit("tenant", "1.00"),
            StrictBudgetLimit("feature", "1.00"),
            StrictBudgetLimit("task", "1.00"),
        ),
        "0.30",
    )
    assert (result.accepted, result.reason, result.scope) == (False, "cap_exceeded", "feature")
    reopened = FileStrictBudgetStore(path)
    assert reopened.totals("tenant").reserved_usd == "0.000000000000"
    assert reopened.totals("task").reserved_usd == "0.000000000000"
    assert reopened.totals("feature").reserved_usd == "0.800000000000"
    assert reopened.reservation("multi-denied").status == "denied"


def test_file_store_serializes_separate_instances_and_fails_closed_on_stale_lock(
    tmp_path: Path,
) -> None:
    path = tmp_path / "budget.journal"
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(
            pool.map(
                lambda index: FileStrictBudgetStore(path).reserve(
                    f"attempt-{index}", LIMITS, "0.30"
                ),
                range(8),
            )
        )
    assert sum(result.accepted for result in results) == 3
    assert FileStrictBudgetStore(path).totals("tenant:acme").reserved_usd == "0.900000000000"

    stale_path = tmp_path / "stale.journal"
    Path(f"{stale_path}.lock").mkdir()
    with pytest.raises(
        RuntimeError, match="verify no owner is active before removing a stale lock"
    ):
        FileStrictBudgetStore(stale_path, lock_timeout_seconds=0.02).reserve(
            "blocked", LIMITS, "0.30"
        )


def test_pending_holds_stay_in_original_window_and_stores_are_isolated() -> None:
    store = InMemoryStrictBudgetStore()
    old_window = (StrictBudgetLimit("tenant:acme|2026-12-25", "1.00"),)
    new_window = (StrictBudgetLimit("tenant:acme|2026-12-26", "1.00"),)
    store.reserve("old-window", old_window, "0.30")
    store.reserve("new-window", new_window, "0.30")
    store.settle("old-window", "0.20")
    assert store.totals("tenant:acme|2026-12-25").settled_usd == "0.200000000000"
    assert store.totals("tenant:acme|2026-12-26").reserved_usd == "0.300000000000"

    isolated = InMemoryStrictBudgetStore()
    assert isolated.reserve(
        "separate-worker", (StrictBudgetLimit("tenant:acme", "0.30"),), "0.30"
    ).accepted


@pytest.mark.asyncio
async def test_policy_releases_when_no_provider_dispatch_occurs() -> None:
    store = InMemoryStrictBudgetStore()
    policy = StrictBudgetPolicy(
        "strict-demo",
        resolve_admission=lambda _request, _ctx: _admission(),
        resolve_actual_usd=lambda _request, _response: "0",
        store=store,
    )
    request = _request()
    context = InterceptorContext(trace_id=request.trace_id)
    result = await policy.around(request, context, lambda _request: _async_response())
    assert result.content == "ok"
    assert store.totals("tenant:acme").reserved_usd == "0.000000000000"
    assert store.reservation("strict-demo:trace-1:1").status == "released"


async def _async_response() -> GavioResponse:
    return _response()


@pytest.mark.asyncio
async def test_policy_blocks_cap_overflow_and_keeps_unknown_dispatched_usage_held() -> None:
    store = InMemoryStrictBudgetStore()
    store.reserve("occupy", LIMITS, "0.8")
    policy = StrictBudgetPolicy(
        "strict-demo",
        resolve_admission=lambda _request, _ctx: _admission(),
        resolve_actual_usd=lambda _request, _response: None,
        store=store,
    )
    request = _request()
    context = InterceptorContext(trace_id=request.trace_id)
    dispatched = False

    async def should_not_run(_request: GavioRequest) -> GavioResponse:
        nonlocal dispatched
        dispatched = True
        return _response()

    with pytest.raises(BudgetExceededError):
        await policy.around(request, context, should_not_run)
    assert not dispatched

    unknown_store = InMemoryStrictBudgetStore()
    unknown_policy = StrictBudgetPolicy(
        "strict-demo",
        resolve_admission=lambda _request, _ctx: _admission(),
        resolve_actual_usd=lambda _request, _response: None,
        store=unknown_store,
    )
    unknown_request = _request("trace-unknown")
    unknown_context = InterceptorContext(trace_id=unknown_request.trace_id)

    async def dispatched_unknown(_request: GavioRequest) -> GavioResponse:
        unknown_context.state["gavio:provider-dispatch-count"] = 1
        return _response(unknown_request.trace_id)

    await unknown_policy.around(unknown_request, unknown_context, dispatched_unknown)
    assert unknown_store.totals("tenant:acme").reserved_usd == "0.300000000000"


@pytest.mark.asyncio
async def test_policy_blocks_when_bound_resolver_cannot_prove_an_operation_bound() -> None:
    def reject_bound(_request: GavioRequest, _ctx: InterceptorContext) -> StrictBudgetAdmission:
        raise ValueError("unknown model has no bound")

    policy = StrictBudgetPolicy(
        "strict-demo",
        resolve_admission=reject_bound,
        resolve_actual_usd=lambda _request, _response: "0",
    )
    request = _request("trace-unbounded")
    context = InterceptorContext(trace_id=request.trace_id)
    dispatched = False

    async def should_not_run(_request: GavioRequest) -> GavioResponse:
        nonlocal dispatched
        dispatched = True
        return _response(request.trace_id)

    with pytest.raises(BudgetExceededError, match="admission unavailable"):
        await policy.around(request, context, should_not_run)
    assert not dispatched


@pytest.mark.asyncio
async def test_policy_settles_exact_actual_amount_after_dispatch() -> None:
    store = InMemoryStrictBudgetStore()
    policy = StrictBudgetPolicy(
        "strict-demo",
        resolve_admission=lambda _request, _ctx: _admission(),
        resolve_actual_usd=lambda _request, _response: "0.20",
        store=store,
    )
    request = _request()
    context = InterceptorContext(trace_id=request.trace_id)

    async def provider_call(_request: GavioRequest) -> GavioResponse:
        context.state["gavio:provider-dispatch-count"] = 1
        return _response()

    await policy.around(request, context, provider_call)
    assert store.totals("tenant:acme").settled_usd == "0.200000000000"
    assert store.totals("tenant:acme").reserved_usd == "0.000000000000"


@pytest.mark.asyncio
async def test_policy_awaits_async_store_methods() -> None:
    class AsyncStore:
        def __init__(self) -> None:
            self.inner = InMemoryStrictBudgetStore()

        async def reserve(self, reservation_id, limits, upper_bound):
            return self.inner.reserve(reservation_id, limits, upper_bound)

        async def release(self, reservation_id):
            return self.inner.release(reservation_id)

        async def settle(self, reservation_id, actual_usd):
            return self.inner.settle(reservation_id, actual_usd)

        async def totals(self, scope):
            return self.inner.totals(scope)

        async def reservation(self, reservation_id):
            return self.inner.reservation(reservation_id)

    store = AsyncStore()
    policy = StrictBudgetPolicy(
        "strict-async",
        resolve_admission=lambda _request, _ctx: _admission(),
        resolve_actual_usd=lambda _request, _response: "0.20",
        store=store,
    )
    request = _request("trace-async-store")
    context = InterceptorContext(trace_id=request.trace_id)

    async def provider_call(_request: GavioRequest) -> GavioResponse:
        context.state["gavio:provider-dispatch-count"] = 1
        return _response(request.trace_id)

    await policy.around(request, context, provider_call)
    assert (await store.totals("tenant:acme")).settled_usd == "0.200000000000"


@pytest.mark.asyncio
async def test_gateway_places_reservation_inside_route_changing_executor_policy() -> None:
    store = InMemoryStrictBudgetStore()
    resolved_models: list[str] = []
    strict = StrictBudgetPolicy(
        "strict-demo",
        resolve_admission=lambda request, _ctx: (
            resolved_models.append(request.model) or _admission()
        ),
        resolve_actual_usd=lambda _request, _response: "0.20",
        store=store,
    )

    class RoutePolicy(ExecutorPolicy):
        @property
        def name(self) -> str:
            return "route-test"

        async def around(self, request, context, call_next):
            return await call_next(replace(request, model="routed-model"))

    gateway = (
        Gateway.builder()
        .adapter(MockProvider())
        .model("mock")
        .use(strict)
        .use(RoutePolicy())
        .build()
    )
    await gateway.complete([{"role": "user", "content": "route me"}])
    assert resolved_models == ["routed-model"]
    assert store.totals("tenant:acme").settled_usd == "0.200000000000"


@pytest.mark.asyncio
async def test_store_errors_fail_closed_before_dispatch_and_keep_post_dispatch_response() -> None:
    class ReservationUnavailable(InMemoryStrictBudgetStore):
        def reserve(self, *args, **kwargs):
            raise RuntimeError("store offline")

    blocked = StrictBudgetPolicy(
        "strict-offline",
        resolve_admission=lambda _request, _ctx: _admission(),
        resolve_actual_usd=lambda _request, _response: "0.2",
        store=ReservationUnavailable(),
    )
    request = _request("trace-store-down")
    context = InterceptorContext(trace_id=request.trace_id)
    dispatched = False

    async def should_not_run(_request: GavioRequest) -> GavioResponse:
        nonlocal dispatched
        dispatched = True
        return _response(request.trace_id)

    with pytest.raises(BudgetExceededError, match="store unavailable"):
        await blocked.around(request, context, should_not_run)
    assert not dispatched

    class SettlementUnavailable(InMemoryStrictBudgetStore):
        def settle(self, *args, **kwargs):
            raise RuntimeError("settlement unavailable")

    settlement_store = SettlementUnavailable()
    policy = StrictBudgetPolicy(
        "strict-settlement-down",
        resolve_admission=lambda _request, _ctx: _admission(),
        resolve_actual_usd=lambda _request, _response: "0.2",
        store=settlement_store,
    )
    dispatched_request = _request("trace-settlement-down")
    dispatched_context = InterceptorContext(trace_id=dispatched_request.trace_id)

    async def provider_call(_request: GavioRequest) -> GavioResponse:
        dispatched_context.state["gavio:provider-dispatch-count"] = 1
        return _response(dispatched_request.trace_id)

    result = await policy.around(dispatched_request, dispatched_context, provider_call)
    assert result.content == "ok"
    assert settlement_store.totals("tenant:acme").reserved_usd == "0.300000000000"

    class ReleaseUnavailable(InMemoryStrictBudgetStore):
        def release(self, *args, **kwargs):
            raise RuntimeError("release unavailable")

    release_store = ReleaseUnavailable()
    release_policy = StrictBudgetPolicy(
        "strict-release-down",
        resolve_admission=lambda _request, _ctx: _admission(),
        resolve_actual_usd=lambda _request, _response: "0",
        store=release_store,
    )
    release_request = _request("trace-release-down")
    release_context = InterceptorContext(trace_id=release_request.trace_id)
    result = await release_policy.around(
        release_request, release_context, lambda _request: _async_response()
    )
    assert result.content == "ok"
    assert release_store.totals("tenant:acme").reserved_usd == "0.300000000000"


@pytest.mark.asyncio
async def test_file_store_works_behind_policy_for_post_dispatch_settlement(tmp_path: Path) -> None:
    path = tmp_path / "policy.journal"
    store = FileStrictBudgetStore(path)
    policy = StrictBudgetPolicy(
        "file-policy",
        resolve_admission=lambda _request, _ctx: _admission(),
        resolve_actual_usd=lambda _request, _response: "0.20",
        store=store,
    )
    request = _request("trace-file-policy")
    context = InterceptorContext(trace_id=request.trace_id)

    async def provider_call(_request: GavioRequest) -> GavioResponse:
        context.state["gavio:provider-dispatch-count"] = 1
        return _response(request.trace_id)

    await policy.around(request, context, provider_call)
    totals = FileStrictBudgetStore(path).totals("tenant:acme")
    assert totals.settled_usd == "0.200000000000"
    assert totals.reserved_usd == "0.000000000000"


@pytest.mark.asyncio
async def test_file_policy_keeps_unknown_dispatched_usage_held_after_reopen(tmp_path: Path) -> None:
    path = tmp_path / "unknown-policy.journal"
    store = FileStrictBudgetStore(path)
    policy = StrictBudgetPolicy(
        "file-policy",
        resolve_admission=lambda _request, _ctx: _admission(),
        resolve_actual_usd=lambda _request, _response: None,
        store=store,
    )
    request = _request("trace-file-unknown")
    context = InterceptorContext(trace_id=request.trace_id)

    async def dispatched_with_unknown_usage(_request: GavioRequest) -> GavioResponse:
        context.state["gavio:provider-dispatch-count"] = 1
        return _response(request.trace_id)

    await policy.around(request, context, dispatched_with_unknown_usage)
    reopened = FileStrictBudgetStore(path)
    record = reopened.reservation("file-policy:trace-file-unknown:1")
    assert record is not None and record.status == "reserved"
    assert reopened.totals("tenant:acme").reserved_usd == "0.300000000000"
