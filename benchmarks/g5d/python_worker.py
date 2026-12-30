"""Run one isolated Python G5d process measurement."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import resource
import sys
import time
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from typing import Any

from validate import SPEC

FIXTURE_MESSAGES = [{"role": "user", "content": "g5d fixed input"}]
FIXTURE_MODEL = "g5d-fixed-mock"
FIXTURE_RESPONSE = "g5d fixed response"
SUPPORTED_VARIANTS = {
    "direct-mock",
    "existing-stable-build",
    "candidate-metadata-only",
    "candidate-durable-local-audit",
    "candidate-shared-budget",
    "candidate-streaming",
}
SHARED_BUDGET_FIXTURE = SPEC["sharedBudgetFixture"]


class _TimedCursor:
    """Record wall time for SQL statements that acquire row locks."""

    def __init__(self, cursor: Any, lock_wait_us: list[float]) -> None:
        self._cursor = cursor
        self._lock_wait_us = lock_wait_us

    def __enter__(self) -> Any:
        self._cursor.__enter__()
        return self

    def __exit__(self, *args: object) -> Any:
        return self._cursor.__exit__(*args)

    def execute(self, query: str, *args: Any, **kwargs: Any) -> Any:
        if "FOR UPDATE" not in query.upper():
            return self._cursor.execute(query, *args, **kwargs)
        started_ns = time.perf_counter_ns()
        try:
            return self._cursor.execute(query, *args, **kwargs)
        finally:
            self._lock_wait_us.append((time.perf_counter_ns() - started_ns) / 1_000.0)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._cursor, name)


class _TimedConnection:
    def __init__(self, connection: Any, lock_wait_us: list[float]) -> None:
        self._connection = connection
        self._lock_wait_us = lock_wait_us

    def cursor(self, *args: Any, **kwargs: Any) -> _TimedCursor:
        return _TimedCursor(
            self._connection.cursor(*args, **kwargs), self._lock_wait_us
        )

    def transaction(self, *args: Any, **kwargs: Any) -> Any:
        return self._connection.transaction(*args, **kwargs)


class _TimedPool:
    """Adapt a psycopg pool to collect the G5d row-lock SQL timings."""

    def __init__(self, pool: Any, lock_wait_us: list[float]) -> None:
        self._pool = pool
        self._lock_wait_us = lock_wait_us

    @contextmanager
    def connection(self, *args: Any, **kwargs: Any):
        with self._pool.connection(*args, **kwargs) as connection:
            yield _TimedConnection(connection, self._lock_wait_us)


class TimedPostgresStrictBudgetStore:
    """Measure the public Python store calls used by StrictBudgetPolicy."""

    def __init__(self, pool: Any) -> None:
        from gavio.interceptors.governance import PostgresStrictBudgetStore

        self.lock_wait_us: list[float] = []
        self.reserve_us: list[float] = []
        self.settle_us: list[float] = []
        self.reserve_count = 0
        self.settle_count = 0
        self._store = PostgresStrictBudgetStore(_TimedPool(pool, self.lock_wait_us))

    async def reserve(self, *args: Any, **kwargs: Any) -> Any:
        started_ns = time.perf_counter_ns()
        self.reserve_count += 1
        try:
            return await self._store.reserve(*args, **kwargs)
        finally:
            self.reserve_us.append((time.perf_counter_ns() - started_ns) / 1_000.0)

    async def release(self, *args: Any, **kwargs: Any) -> Any:
        return await self._store.release(*args, **kwargs)

    async def settle(self, *args: Any, **kwargs: Any) -> Any:
        started_ns = time.perf_counter_ns()
        self.settle_count += 1
        try:
            return await self._store.settle(*args, **kwargs)
        finally:
            self.settle_us.append((time.perf_counter_ns() - started_ns) / 1_000.0)

    async def totals(self, *args: Any, **kwargs: Any) -> Any:
        return await self._store.totals(*args, **kwargs)

    async def reservation(self, *args: Any, **kwargs: Any) -> Any:
        return await self._store.reservation(*args, **kwargs)


def postgres_storage_bytes(pool: Any) -> int:
    table_names = [
        "gavio_strict_budget_reservations",
        "gavio_strict_budget_reservation_scopes",
        "gavio_strict_budget_totals",
    ]
    with pool.connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """SELECT COALESCE(SUM(pg_total_relation_size(
                           format('%I.%I', current_schema(), table_name)::regclass
                       )), 0)::bigint
                   FROM unnest(%s::text[]) AS relations(table_name)""",
            (table_names,),
        )
        row = cursor.fetchone()
    return int(row[0])


class FixedBenchmarkProvider:
    """The SDK-specific mock transport with exactly repeatable text output."""

    def __init__(self, base: Any) -> None:
        self._base = base(response=FIXTURE_RESPONSE, model_version="g5d-fixed-1")
        self.dispatch_count = 0
        self._call_started_ns = 0
        self.last_first_chunk_us: float | None = None
        self.last_first_caller_event_us: float | None = None
        self.last_stream_completion_us: float | None = None

    @property
    def provider_name(self) -> str:
        return self._base.provider_name

    async def complete(self, request: Any) -> Any:
        self.dispatch_count += 1
        return await self._base.complete(request)

    async def stream(self, request: Any):
        self.dispatch_count += 1
        words = FIXTURE_RESPONSE.split(" ")
        for index, word in enumerate(words):
            if self.last_first_chunk_us is None:
                self.last_first_chunk_us = (
                    time.perf_counter_ns() - self._call_started_ns
                ) / 1_000.0
            yield word + (" " if index < len(words) - 1 else "")

    def build_stream_response(
        self, request: Any, content: str, started_at: float
    ) -> Any:
        return self._base.build_stream_response(request, content, started_at)

    def endpoint_regions_for(self, request: Any) -> Any:
        return self._base.endpoint_regions_for(request)

    @property
    def supports_pdfs(self) -> bool:
        return self._base.supports_pdfs

    async def embed(self, request: Any) -> Any:
        return await self._base.embed(request)

    async def health_check(self) -> bool:
        return True

    @property
    def reported_model_version(self) -> str:
        return "g5d-fixed-1"


def peak_rss_bytes() -> int:
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(value if sys.platform == "darwin" else value * 1024)


async def run_worker(args: argparse.Namespace) -> dict[str, Any]:
    source_tree = Path(args.source_tree).resolve()
    package_dir = source_tree / "packages" / "gavio-py"
    if not package_dir.is_dir():
        raise ValueError(f"Python SDK source is missing under {source_tree}")
    sys.path.insert(0, str(package_dir))

    from gavio.gateway import Gateway
    from gavio.providers.mock import MockProvider
    from gavio.request import GavioRequest
    from gavio.types import Provider

    provider = FixedBenchmarkProvider(MockProvider)
    gateway = None
    sink = None
    budget_pool = None
    budget_store: TimedPostgresStrictBudgetStore | None = None
    budget_scope: str | None = None
    budget_initial_totals = None
    budget_recovery_us: float | None = None
    run_dir = Path(args.run_dir).resolve()
    run_dir.mkdir(parents=True, exist_ok=True)

    if args.variant == "direct-mock":
        pass
    elif args.variant in {"existing-stable-build", "candidate-metadata-only"}:
        gateway = Gateway.builder().adapter(provider).model(FIXTURE_MODEL).build()
    elif args.variant == "candidate-durable-local-audit":
        from gavio.interceptors.audit.interceptor import AuditInterceptor
        from gavio.interceptors.audit.sinks.jsonl import JsonlSink

        sink = JsonlSink(run_dir / "audit.jsonl", fsync=True)
        gateway = (
            Gateway.builder()
            .adapter(provider)
            .model(FIXTURE_MODEL)
            .use(AuditInterceptor(sink=sink))
            .build()
        )
    elif args.variant == "candidate-shared-budget":
        database_url = os.environ.get("GAVIO_TEST_DATABASE_URL")
        schema = os.environ.get("GAVIO_TEST_POSTGRES_SCHEMA")
        budget_scope = args.scope
        if not database_url or not schema:
            raise ValueError(
                "candidate-shared-budget requires GAVIO_TEST_DATABASE_URL and "
                "GAVIO_TEST_POSTGRES_SCHEMA"
            )
        if not budget_scope:
            raise ValueError("candidate-shared-budget requires a run scope")
        if args.previous_calls < 0:
            raise ValueError("previous-calls cannot be negative")
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", schema):
            raise ValueError(
                "GAVIO_TEST_POSTGRES_SCHEMA must be a simple SQL identifier"
            )

        from gavio.interceptors.governance import (
            StrictBudgetAdmission,
            StrictBudgetLimit,
            StrictBudgetPolicy,
        )
        from psycopg_pool import ConnectionPool

        budget_pool = ConnectionPool(
            conninfo=database_url,
            kwargs={"options": f"-c search_path={schema}"},
            min_size=1,
            max_size=8,
            open=True,
        )
        budget_store = TimedPostgresStrictBudgetStore(budget_pool)
        recovery_started_ns = time.perf_counter_ns()
        budget_initial_totals = await budget_store.totals(budget_scope)
        budget_recovery_us = (time.perf_counter_ns() - recovery_started_ns) / 1_000.0

        def resolve_admission(_request: Any, _ctx: Any) -> Any:
            return StrictBudgetAdmission(
                limits=(
                    StrictBudgetLimit(
                        budget_scope, SHARED_BUDGET_FIXTURE["scopeCapUsd"]
                    ),
                ),
                request_upper_bound_usd=SHARED_BUDGET_FIXTURE["requestUpperBoundUsd"],
            )

        policy = StrictBudgetPolicy(
            policy_id=budget_scope,
            resolve_admission=resolve_admission,
            resolve_actual_usd=lambda _request, _response: SHARED_BUDGET_FIXTURE[
                "actualUsd"
            ],
            store=budget_store,
        )
        gateway = (
            Gateway.builder().adapter(provider).model(FIXTURE_MODEL).use(policy).build()
        )
    elif args.variant == "candidate-streaming":
        gateway = Gateway.builder().adapter(provider).model(FIXTURE_MODEL).build()
    else:
        raise ValueError(f"unsupported Python G5d variant {args.variant!r}")

    request = GavioRequest(
        messages=FIXTURE_MESSAGES,
        model=FIXTURE_MODEL,
        provider=Provider.coerce(provider.provider_name),
    )
    call_count = args.warmup + args.observations
    latencies: list[float] = []
    provider_first_chunk_us: list[float] = []
    first_caller_event_us: list[float] = []
    stream_completion_us: list[float] = []
    shared_budget_lock_wait_us: list[float] = []
    output_digest = hashlib.sha256()

    async def invoke(call_started_ns: int) -> str:
        provider._call_started_ns = call_started_ns
        provider.last_first_chunk_us = None
        provider.last_first_caller_event_us = None
        provider.last_stream_completion_us = None
        if args.variant == "direct-mock":
            response = await provider.complete(request)
            return response.content
        if args.variant == "candidate-streaming":
            chunks: list[str] = []
            first_event_ns: int | None = None
            async for chunk in gateway.stream(messages=FIXTURE_MESSAGES):
                if first_event_ns is None:
                    first_event_ns = time.perf_counter_ns()
                chunks.append(chunk)
            if first_event_ns is None or provider.last_first_chunk_us is None:
                raise RuntimeError(
                    "stream did not produce a provider chunk and caller event"
                )
            provider.last_first_caller_event_us = (
                first_event_ns - call_started_ns
            ) / 1_000.0
            provider.last_stream_completion_us = (
                time.perf_counter_ns() - call_started_ns
            ) / 1_000.0
            return "".join(chunks)
        response = await gateway.complete(FIXTURE_MESSAGES)
        return response.content

    cpu_started_ns = time.process_time_ns()
    measurement_started_ns = 0
    for index in range(call_count):
        started_ns = time.perf_counter_ns()
        if index == args.warmup:
            measurement_started_ns = started_ns
        lock_wait_start = (
            len(budget_store.lock_wait_us) if budget_store is not None else 0
        )
        content = await invoke(started_ns)
        elapsed_us = (time.perf_counter_ns() - started_ns) / 1_000.0
        if index >= args.warmup:
            latencies.append(elapsed_us)
            output_digest.update(content.encode("utf-8"))
            output_digest.update(b"\n")
            if args.variant == "candidate-streaming":
                if (
                    provider.last_first_chunk_us is None
                    or provider.last_first_caller_event_us is None
                    or provider.last_stream_completion_us is None
                ):
                    raise RuntimeError("stream latency metrics were not captured")
                provider_first_chunk_us.append(provider.last_first_chunk_us)
                first_caller_event_us.append(provider.last_first_caller_event_us)
                stream_completion_us.append(provider.last_stream_completion_us)
            if budget_store is not None:
                shared_budget_lock_wait_us.append(
                    sum(budget_store.lock_wait_us[lock_wait_start:])
                )
    measurement_elapsed_seconds = (
        time.perf_counter_ns() - measurement_started_ns
    ) / 1e9

    shutdown_drain_us = 0.0
    if sink is not None:
        drain_started_ns = time.perf_counter_ns()
        await sink.close()
        shutdown_drain_us = (time.perf_counter_ns() - drain_started_ns) / 1_000.0

    samples: dict[str, Any] = {
        "latencyUs": latencies,
        "throughputPerSecond": args.observations / measurement_elapsed_seconds,
        "peakRssBytes": peak_rss_bytes(),
        "cpuTimeUs": (time.process_time_ns() - cpu_started_ns) / 1_000.0,
        "errorCount": 0,
    }
    if args.variant == "candidate-durable-local-audit":
        audit_path = run_dir / "audit.jsonl"
        records = [
            line for line in audit_path.read_text(encoding="utf-8").splitlines() if line
        ]
        if len(records) != call_count:
            raise RuntimeError(
                f"audit record count {len(records)} differs from {call_count}"
            )
        if any(json.loads(line).get("status") != "ok" for line in records):
            raise RuntimeError("durable audit output contains a non-ok record")
        samples.update(
            {
                "auditRecords": len(records),
                "droppedAuditEvents": 0,
                "queueBacklogMax": 0,
                "shutdownDrainUs": shutdown_drain_us,
                "fsyncEnabled": sink.fsync,
            }
        )
    if args.variant == "candidate-streaming":
        samples.update(
            {
                "providerFirstChunkUs": provider_first_chunk_us,
                "firstCallerEventUs": first_caller_event_us,
                "streamCompletionUs": stream_completion_us,
            }
        )

    budget_checks_pass = True
    if budget_store is not None and budget_pool is not None:
        if budget_initial_totals is None or budget_scope is None:
            raise RuntimeError("shared-budget store recovery state was not captured")
        budget_final_totals = await budget_store.totals(budget_scope)
        expected_settled = Decimal(budget_initial_totals.settled_usd) + (
            Decimal(SHARED_BUDGET_FIXTURE["actualUsd"]) * call_count
        )
        expected_before = (
            Decimal(SHARED_BUDGET_FIXTURE["actualUsd"]) * args.previous_calls
        )
        budget_checks_pass = (
            Decimal(budget_initial_totals.settled_usd) == expected_before
            and Decimal(budget_initial_totals.reserved_usd) == 0
            and Decimal(budget_final_totals.settled_usd) == expected_settled
            and Decimal(budget_final_totals.reserved_usd) == 0
            and budget_store.reserve_count == call_count
            and budget_store.settle_count == call_count
        )
        samples.update(
            {
                "lockWaitUs": shared_budget_lock_wait_us,
                "reserveUs": budget_store.reserve_us[args.warmup :],
                "settleUs": budget_store.settle_us[args.warmup :],
                "recoveryUs": budget_recovery_us,
                "storageBytes": postgres_storage_bytes(budget_pool),
            }
        )

    output_digest_hex = "sha256:" + output_digest.hexdigest()
    checks = {
        "pass": len(latencies) == args.observations
        and provider.dispatch_count == call_count
        and budget_checks_pass,
        "callCount": call_count,
        "providerDispatches": provider.dispatch_count,
        "outputDigest": output_digest_hex,
    }
    if budget_store is not None and budget_initial_totals is not None:
        checks.update(
            {
                "reservations": budget_store.reserve_count,
                "settlements": budget_store.settle_count,
                "persistedSettledUsdBefore": budget_initial_totals.settled_usd,
                "persistedSettledUsdAfter": budget_final_totals.settled_usd,
            }
        )
    result = {
        "sdk": "python",
        "variant": args.variant,
        "samples": samples,
        "checks": checks,
    }
    if budget_pool is not None:
        budget_pool.close()
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-tree", required=True)
    parser.add_argument("--variant", choices=sorted(SUPPORTED_VARIANTS), required=True)
    parser.add_argument("--warmup", type=int, required=True)
    parser.add_argument("--observations", type=int, required=True)
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--scope")
    parser.add_argument("--previous-calls", type=int, default=0)
    args = parser.parse_args(argv)
    if args.warmup < 0 or args.observations < 1:
        parser.error("warmup must be non-negative and observations must be positive")
    try:
        result = asyncio.run(run_worker(args))
    except Exception as error:  # noqa: BLE001 - process failure is part of the smoke gate
        print(f"G5d Python worker failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
