from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from uuid import uuid4

import pytest

from gavio.interceptors.governance import PostgresStrictBudgetStore, StrictBudgetLimit

DATABASE_URL = os.environ.get("GAVIO_TEST_DATABASE_URL")
SCHEMA = os.environ.get("GAVIO_TEST_POSTGRES_SCHEMA", "public")
VECTOR_PATH = (
    Path(__file__).resolve().parents[4] / "test-vectors/governance/postgres-strict-budget.json"
)
VECTOR = json.loads(VECTOR_PATH.read_text(encoding="utf-8"))

pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="PostgreSQL integration URL is not set")


@pytest.fixture
def store():
    psycopg_pool = pytest.importorskip("psycopg_pool")
    pool = psycopg_pool.ConnectionPool(
        conninfo=DATABASE_URL,
        kwargs={"options": f"-c search_path={SCHEMA}"},
        min_size=1,
        max_size=12,
        open=True,
    )
    try:
        yield PostgresStrictBudgetStore(pool)
    finally:
        pool.close()


@pytest.mark.asyncio
async def test_postgres_store_preserves_exact_amounts_and_restart_vectors(store) -> None:
    suffix = uuid4().hex
    scopes = (
        StrictBudgetLimit(f"tenant:{suffix}", VECTOR["capUsd"]),
        StrictBudgetLimit(f"feature:{suffix}", VECTOR["capUsd"]),
    )
    assert (
        await store.reserve(f"accepted:{suffix}", scopes, VECTOR["firstUpperBoundUsd"])
    ).accepted
    reused = await store.reserve(f"accepted:{suffix}", scopes, VECTOR["firstUpperBoundUsd"])
    assert reused.reason == VECTOR["expectedDuplicateReason"]
    denied = await store.reserve(f"denied:{suffix}", scopes, VECTOR["secondUpperBoundUsd"])
    assert (denied.accepted, denied.reason, denied.scope) == (
        False,
        VECTOR["expectedDeniedReason"],
        f"tenant:{suffix}",
    )
    settled = await store.settle(f"accepted:{suffix}", VECTOR["settlementActualUsd"])
    assert (settled.status, settled.overage_usd, settled.replayed) == (
        VECTOR["expectedSettlementStatus"],
        VECTOR["expectedOverageUsd"],
        False,
    )
    assert (
        await store.settle(f"accepted:{suffix}", VECTOR["settlementActualUsd"])
    ).replayed is VECTOR["settlementReplay"]
    with pytest.raises(ValueError, match="conflicting settlement"):
        await store.settle(f"accepted:{suffix}", VECTOR["conflictingSettlementUsd"])
    assert (await store.totals(f"tenant:{suffix}")).settled_usd == VECTOR["expectedSettledUsd"]
    assert (await store.totals(f"feature:{suffix}")).reserved_usd == VECTOR[
        "expectedReservedAfterSettlementUsd"
    ]
    assert (await store.reservation(f"denied:{suffix}")).status == "denied"

    released_id = f"released:{suffix}"
    assert (await store.reserve(released_id, (scopes[0],), VECTOR["releaseUpperBoundUsd"])).accepted
    assert await store.release(released_id)
    assert await store.release(released_id)
    assert (await store.reservation(released_id)).status == VECTOR["expectedReleaseStatus"]

    psycopg_pool = pytest.importorskip("psycopg_pool")
    restarted_pool = psycopg_pool.ConnectionPool(
        conninfo=DATABASE_URL,
        kwargs={"options": f"-c search_path={SCHEMA}"},
        min_size=1,
        max_size=2,
        open=True,
    )
    try:
        restarted_store = PostgresStrictBudgetStore(restarted_pool)
        assert (await restarted_store.reservation(f"accepted:{suffix}")).status == VECTOR[
            "expectedSettlementStatus"
        ]
        assert (await restarted_store.totals(f"tenant:{suffix}")).settled_usd == VECTOR[
            "expectedSettledUsd"
        ]
    finally:
        restarted_pool.close()


@pytest.mark.asyncio
async def test_postgres_store_serializes_concurrent_reservations(store) -> None:
    suffix = uuid4().hex
    limits = (StrictBudgetLimit(f"concurrent:{suffix}", "1.000000000000"),)
    results = await asyncio.gather(
        *(
            store.reserve(f"worker-{suffix}-{index}", limits, "0.300000000000")
            for index in range(12)
        )
    )
    assert sum(result.accepted for result in results) == 3
    assert (await store.totals(limits[0].scope)).reserved_usd == "0.900000000000"
