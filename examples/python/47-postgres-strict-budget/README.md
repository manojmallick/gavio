# PostgreSQL shared strict-budget reservations (Python)

This example uses the optional PostgreSQL store for shared reservations. It
reserves USD 0.30 under a USD 1.00 scope, settles USD 0.20, then prints the
database-backed totals. It makes no provider request.

Before running it, apply the shared migration from the repository root with
`psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f schemas/postgres/V001__strict_budget_reservations.sql`.
Set `DATABASE_URL` to the same database and schema that every worker will use.

```bash
pip install -e 'packages/gavio-py[postgres]'
export DATABASE_URL='postgresql:///gavio'
python examples/python/47-postgres-strict-budget/postgres_strict_budget.py
```

This local URL uses your PostgreSQL client defaults. Supply a protected
`DATABASE_URL` value when authentication or a remote host is required. The
application owns the pool lifecycle. Reservation admission fails closed when
PostgreSQL cannot be reached. After a provider dispatch, settlement errors
leave the reservation held for reconciliation.
