# PostgreSQL strict-budget store

`PostgresStrictBudgetStore` coordinates strict-budget holds across processes
and hosts through one PostgreSQL database. The Python and JavaScript adapters
use injected pools. The Java adapter accepts a JDBC `DataSource`. Gavio core
packages do not require a database driver.

## Migration

Apply the shared
[`V001` migration](https://github.com/manojmallick/gavio/blob/main/schemas/postgres/V001__strict_budget_reservations.sql)
before creating stores. Run it in the schema selected by every application
pool. Adapters do not migrate schemas automatically. The migration is
idempotent.

Amounts use integer multiples of 10⁻¹² USD in PostgreSQL `NUMERIC` columns.
Each reservation locks scope rows in sorted order and updates all configured
scopes in one transaction. Duplicate reservation IDs are rejected.

## Python

Install `pip install 'gavio[postgres]'`. Pass an open psycopg 3 synchronous
`ConnectionPool` to `PostgresStrictBudgetStore`. Calls run in worker threads so
database waits do not block the asyncio event loop. The application owns and
closes the pool.

## JavaScript

Pass a `pg.Pool` to `PostgresStrictBudgetStore`. The driver remains an
application dependency.

## Java

Pass a JDBC `DataSource` to `PostgresStrictBudgetStore`. The application adds a
PostgreSQL JDBC driver at runtime. The `DataSource` must return auto-commit
connections so the store can own each reservation transaction.

## Failure behavior

Database errors during reservation block before provider dispatch. A settlement
error after dispatch keeps the hold open and records a pending outcome. A
release error is also reported as pending. The store does not decide whether a
caller-supplied upper bound is sufficient, reconcile provider invoices, or
expire unresolved reservations. Plan database availability, backups,
connection limits, access controls, and retention for the application.

The cross-SDK concurrency and restart checks run in the dedicated PostgreSQL
CI job. [Example 47](https://github.com/manojmallick/gavio/tree/main/examples/python/47-postgres-strict-budget)
shows the store API in each SDK.
