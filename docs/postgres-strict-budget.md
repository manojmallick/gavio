# PostgreSQL strict-budget reservations

`PostgresStrictBudgetStore` coordinates strict-budget holds across processes
and hosts through one PostgreSQL database. The Python and JavaScript adapters
use injected pools. The Java adapter accepts an injected JDBC `DataSource`. No
database driver is required by the Gavio core libraries.

## Schema setup

All three adapters use the same versioned schema. Apply
[`V001__strict_budget_reservations.sql`](../schemas/postgres/V001__strict_budget_reservations.sql)
before creating stores.

```bash
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 \
  -f schemas/postgres/V001__strict_budget_reservations.sql
```

The migration is idempotent and uses the connection's active schema. Run it in
the schema that all application pools will select. Adapters do not run schema
migrations automatically. Keep reservation and scope rows for at least as long
as unresolved provider outcomes may need reconciliation.

Amounts are stored as integer multiples of 10⁻¹² USD in PostgreSQL `NUMERIC`
columns. Reservations lock scope rows in sorted order and update all selected
scopes in one transaction. A unique reservation key prevents a repeated ID
from creating another hold. A multi-scope admission either reserves every
scope or none of them.

## Python

Install the optional pool dependency with `pip install 'gavio[postgres]'`.
The Python adapter accepts a psycopg 3 synchronous `ConnectionPool` and runs
its database operations in worker threads so network waits do not block the
asyncio event loop.

```python
import os

from psycopg_pool import ConnectionPool
from gavio.interceptors.governance import PostgresStrictBudgetStore

pool = ConnectionPool(conninfo=os.environ["DATABASE_URL"], min_size=1, max_size=8, open=True)
store = PostgresStrictBudgetStore(pool)
# Pass store=store to StrictBudgetPolicy.
```

The application owns the pool lifecycle and should close it during shutdown.

## JavaScript

Pass a pool implementing the small `connect` and client `query` interface. The
example uses the `pg` package. Gavio has no mandatory PostgreSQL dependency.

```typescript
import pg from 'pg'
import { PostgresStrictBudgetStore } from 'gavio/interceptors/governance'

const pool = new pg.Pool({ connectionString: process.env.DATABASE_URL })
const store = new PostgresStrictBudgetStore(pool)
// Pass store to StrictBudgetPolicy. Close pool when the application stops.
```

## Java

Pass a standard JDBC `DataSource`. Include a PostgreSQL JDBC driver in the
application runtime. The `DataSource` must return auto-commit connections so
the store can own each reservation transaction.

```java
import io.gavio.interceptors.governance.PostgresStrictBudgetStore;
import org.postgresql.ds.PGSimpleDataSource;

var dataSource = new PGSimpleDataSource();
dataSource.setURL(System.getenv("GAVIO_JDBC_URL"));
var store = new PostgresStrictBudgetStore(dataSource);
// Pass store to StrictBudgetPolicy.builder(...).store(store).
```

## Failure behavior and limits

- PostgreSQL errors during reservation happen before provider dispatch and the
  policy blocks admission.
- A settlement error after dispatch leaves the reservation held and records a
  pending settlement for reconciliation.
- Release errors also leave a held reservation and are reported as pending.
- In-memory stores remain process-local. File stores remain limited to a
  same-host local POSIX filesystem. PostgreSQL is the shared-database option.
- The store does not calculate token cost, prove that the caller's upper bound
  is sufficient, reconcile provider invoices, or expire unresolved holds.
- Scope and reservation rows grow over time. Configure database backup,
  availability, connection limits, access controls, and a reviewed retention
  process for the application.

Example 47 contains a minimal runnable sample for each SDK. The dedicated
cross-SDK PostgreSQL harness verifies shared-cap concurrency with all three
SDKs racing against one scope. The PostgreSQL lifecycle suites all consume the
same [strict-budget test vector](../test-vectors/governance/postgres-strict-budget.json)
for precision, reservation reuse, settlement replay and overage, and release.
