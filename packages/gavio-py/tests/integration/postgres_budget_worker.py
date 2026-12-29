from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path

from psycopg_pool import ConnectionPool

from gavio.interceptors.governance import PostgresStrictBudgetStore, StrictBudgetLimit

database_url = os.environ["GAVIO_TEST_DATABASE_URL"]
schema = os.environ["GAVIO_TEST_POSTGRES_SCHEMA"]
scope = os.environ["GAVIO_TEST_SHARED_SCOPE"]
barrier = Path(os.environ["GAVIO_TEST_BARRIER_DIR"])
async def main() -> None:
    pool = ConnectionPool(
        conninfo=database_url,
        kwargs={"options": f"-c search_path={schema}"},
        min_size=1,
        max_size=2,
        open=True,
    )
    try:
        (barrier / "python.ready").write_text("ready", encoding="utf-8")
        deadline = time.monotonic() + 30
        while not (barrier / "go").exists():
            if time.monotonic() >= deadline:
                raise TimeoutError("cross-SDK PostgreSQL test barrier did not open")
            await asyncio.sleep(0.01)
        result = await PostgresStrictBudgetStore(pool).reserve(
            "cross-python", (StrictBudgetLimit(scope, "1.000000000000"),), "0.400000000000"
        )
        print(json.dumps({"sdk": "python", "accepted": result.accepted, "reason": result.reason}))
    finally:
        pool.close()


asyncio.run(main())
