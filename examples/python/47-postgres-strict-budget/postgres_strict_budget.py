from __future__ import annotations

import asyncio
import os
from uuid import uuid4

from psycopg_pool import ConnectionPool

from gavio.interceptors.governance import PostgresStrictBudgetStore, StrictBudgetLimit


async def main() -> None:
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise SystemExit("Set DATABASE_URL to a PostgreSQL connection string")

    schema = os.environ.get("GAVIO_TEST_POSTGRES_SCHEMA")
    pool_kwargs = {"options": f"-c search_path={schema}"} if schema else {}
    pool = ConnectionPool(
        conninfo=database_url, kwargs=pool_kwargs, min_size=1, max_size=4, open=True
    )
    try:
        store = PostgresStrictBudgetStore(pool)
        suffix = uuid4().hex
        scope = f"example:tenant:{suffix}"
        limits = (StrictBudgetLimit(scope, "1.000000000000"),)
        reservation_id = f"example-47:{suffix}"
        result = await store.reserve(reservation_id, limits, "0.300000000000")
        if not result.accepted:
            raise RuntimeError(f"reservation blocked: {result.reason}")
        print(f"Admission: {result.reason}")
        print(f"Held USD: {(await store.totals(scope)).reserved_usd}")

        settlement = await store.settle(reservation_id, "0.200000000000")
        totals = await store.totals(scope)
        print(f"Settlement: {settlement.status}")
        print(f"Settled USD: {totals.settled_usd}")
        print(f"Reserved USD: {totals.reserved_usd}")
    finally:
        pool.close()


asyncio.run(main())
