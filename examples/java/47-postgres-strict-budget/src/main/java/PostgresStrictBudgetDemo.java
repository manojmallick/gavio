import io.gavio.interceptors.governance.PostgresStrictBudgetStore;
import io.gavio.interceptors.governance.StrictBudgetStore;
import java.util.List;
import java.util.UUID;
import org.postgresql.ds.PGSimpleDataSource;

/** PostgreSQL strict-budget reservation demonstration. */
public final class PostgresStrictBudgetDemo {
    public static void main(String[] args) {
        String jdbcUrl = System.getenv("GAVIO_JDBC_URL");
        if (jdbcUrl == null || jdbcUrl.isBlank()) {
            throw new IllegalStateException("Set GAVIO_JDBC_URL to a JDBC PostgreSQL connection string");
        }
        PGSimpleDataSource dataSource = new PGSimpleDataSource();
        dataSource.setURL(jdbcUrl);
        String databaseUser = System.getenv("GAVIO_DB_USER");
        if (databaseUser != null && !databaseUser.isBlank()) dataSource.setUser(databaseUser);
        String databasePassword = System.getenv("GAVIO_DB_PASSWORD");
        if (databasePassword != null) dataSource.setPassword(databasePassword);
        String schema = System.getenv("GAVIO_TEST_POSTGRES_SCHEMA");
        if (schema != null && !schema.isBlank()) dataSource.setOptions("-c search_path=" + schema);

        PostgresStrictBudgetStore store = new PostgresStrictBudgetStore(dataSource);
        String suffix = UUID.randomUUID().toString();
        String scope = "example:tenant:" + suffix;
        String reservationId = "example-47:" + suffix;
        List<StrictBudgetStore.Limit> limits = List.of(new StrictBudgetStore.Limit(scope, "1.000000000000"));
        StrictBudgetStore.ReserveResult result = store.reserve(reservationId, limits, "0.300000000000");
        if (!result.accepted()) throw new IllegalStateException("reservation blocked: " + result.reason());
        System.out.println("Admission: " + result.reason());
        System.out.println("Held USD: " + store.totals(scope).reservedUsd());

        StrictBudgetStore.SettlementResult settlement = store.settle(reservationId, "0.200000000000");
        StrictBudgetStore.Totals totals = store.totals(scope);
        System.out.println("Settlement: " + settlement.status());
        System.out.println("Settled USD: " + totals.settledUsd());
        System.out.println("Reserved USD: " + totals.reservedUsd());
    }
}
