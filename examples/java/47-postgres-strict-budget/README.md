# PostgreSQL shared strict-budget reservations (Java)

This example uses the optional PostgreSQL store for shared reservations. It
reserves USD 0.30 under a USD 1.00 scope, settles USD 0.20, then prints the
database-backed totals. It makes no provider request.

Before running it, apply the shared migration from the repository root with
`psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f schemas/postgres/V001__strict_budget_reservations.sql`.
Set `GAVIO_JDBC_URL` to the same database and schema that every worker will use.

This example uses the v4.2 development API. From the repository root, install
the Java SDK from this checkout before running the sample.

```bash
mvn -B -q -f packages/gavio-java/pom.xml install -DskipTests
cd examples/java/47-postgres-strict-budget
export GAVIO_JDBC_URL='jdbc:postgresql://localhost:5432/gavio'
mvn -q compile exec:java
```

If the database requires authentication, provide `GAVIO_DB_USER` and
`GAVIO_DB_PASSWORD` through your shell or secret manager. The JDBC driver is an
application dependency. Reservation admission fails closed when PostgreSQL
cannot be reached. After a provider dispatch, settlement errors leave the
reservation held for reconciliation.
