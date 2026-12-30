# PostgreSQL shared strict-budget reservations (JavaScript)

This example uses the optional PostgreSQL store for shared reservations. It
reserves USD 0.30 under a USD 1.00 scope, settles USD 0.20, then prints the
database-backed totals. It makes no provider request.

Before running it, apply the shared migration from the repository root with
`psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f schemas/postgres/V001__strict_budget_reservations.sql`.
Set `DATABASE_URL` to the same database and schema that every worker will use.

This example uses the v4.2 development API. From the repository root, build
and pack the local JavaScript SDK before installing the tarball in the example.

```bash
npm --prefix packages/gavio-js ci
npm --prefix packages/gavio-js run build
JS_PACKAGE_VERSION="$(node -p "require('./packages/gavio-js/package.json').version")"
mkdir -p /tmp/gavio-postgres-example
npm --prefix packages/gavio-js pack --pack-destination /tmp/gavio-postgres-example
cd examples/javascript/47-postgres-strict-budget
npm install "/tmp/gavio-postgres-example/gavio-${JS_PACKAGE_VERSION}.tgz"
export DATABASE_URL='postgresql:///gavio'
node postgres-strict-budget.mjs
```

This local URL uses your PostgreSQL client defaults. Supply a protected
`DATABASE_URL` value when authentication or a remote host is required. The
PostgreSQL driver is injected through `pg.Pool`. Reservation admission fails
closed when PostgreSQL cannot be reached. After a provider dispatch, settlement
errors leave the reservation held for reconciliation.
