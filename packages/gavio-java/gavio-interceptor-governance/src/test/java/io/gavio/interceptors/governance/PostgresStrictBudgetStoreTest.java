package io.gavio.interceptors.governance;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

import io.gavio.json.Json;
import io.gavio.interceptors.governance.StrictBudgetStore.Limit;
import java.io.IOException;
import java.net.URI;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import org.junit.jupiter.api.Test;
import org.postgresql.ds.PGSimpleDataSource;

class PostgresStrictBudgetStoreTest {
    @Test
    void preservesExactAmountsAndReservationLifecycle() throws IOException {
        Map<String, Object> vector = vectors();
        PostgresStrictBudgetStore store = store();
        String suffix = UUID.randomUUID().toString();
        List<Limit> limits = List.of(
                new Limit("tenant:" + suffix, value(vector, "capUsd")),
                new Limit("feature:" + suffix, value(vector, "capUsd")));

        assertTrue(store.reserve("accepted:" + suffix, limits, value(vector, "firstUpperBoundUsd")).accepted());
        assertEquals(value(vector, "expectedDuplicateReason"), store.reserve(
                "accepted:" + suffix, limits, value(vector, "firstUpperBoundUsd")).reason());
        StrictBudgetStore.ReserveResult denied = store.reserve(
                "denied:" + suffix, limits, value(vector, "secondUpperBoundUsd"));
        assertFalse(denied.accepted());
        assertEquals(value(vector, "expectedDeniedReason"), denied.reason());
        assertEquals("tenant:" + suffix, denied.scope());

        StrictBudgetStore.SettlementResult settled = store.settle(
                "accepted:" + suffix, value(vector, "settlementActualUsd"));
        assertEquals(value(vector, "expectedSettlementStatus"), settled.status());
        assertEquals(value(vector, "expectedOverageUsd"), settled.overageUsd());
        assertEquals(vector.get("settlementReplay"), store.settle(
                "accepted:" + suffix, value(vector, "settlementActualUsd")).replayed());
        assertThrows(IllegalArgumentException.class,
                () -> store.settle("accepted:" + suffix, value(vector, "conflictingSettlementUsd")));
        assertEquals(value(vector, "expectedSettledUsd"), store.totals("tenant:" + suffix).settledUsd());
        assertEquals(value(vector, "expectedReservedAfterSettlementUsd"),
                store.totals("feature:" + suffix).reservedUsd());
        assertEquals("denied", store.reservation("denied:" + suffix).status());

        PostgresStrictBudgetStore reopenedStore = store();
        assertEquals(value(vector, "expectedSettlementStatus"),
                reopenedStore.reservation("accepted:" + suffix).status());
        assertEquals(value(vector, "expectedSettledUsd"), reopenedStore.totals("tenant:" + suffix).settledUsd());

        String releasedId = "released:" + suffix;
        assertTrue(store.reserve(releasedId, List.of(limits.get(0)), value(vector, "releaseUpperBoundUsd")).accepted());
        assertTrue(store.release(releasedId));
        assertTrue(store.release(releasedId));
        assertEquals(value(vector, "expectedReleaseStatus"), store.reservation(releasedId).status());
    }

    @Test
    void serializesConcurrentReservationsAgainstOneSharedScope() throws Exception {
        PostgresStrictBudgetStore store = store();
        String scope = "concurrent:" + UUID.randomUUID();
        List<Limit> limits = List.of(new Limit(scope, "1.000000000000"));
        var executor = Executors.newFixedThreadPool(12);
        CountDownLatch start = new CountDownLatch(1);
        try {
            List<java.util.concurrent.Future<StrictBudgetStore.ReserveResult>> futures = new ArrayList<>();
            for (int index = 0; index < 12; index++) {
                int attempt = index;
                futures.add(executor.submit(() -> {
                    start.await();
                    return store.reserve("worker:" + scope + ":" + attempt, limits, "0.300000000000");
                }));
            }
            start.countDown();
            int accepted = 0;
            for (var future : futures) if (future.get().accepted()) accepted++;
            assertEquals(3, accepted);
            assertEquals("0.900000000000", store.totals(scope).reservedUsd());
        } finally {
            executor.shutdownNow();
        }
    }

    static PostgresStrictBudgetStore store() {
        String url = System.getenv("GAVIO_TEST_DATABASE_URL");
        assumeTrue(url != null && !url.isBlank(), "PostgreSQL integration URL is not set");
        String schema = System.getenv().getOrDefault("GAVIO_TEST_POSTGRES_SCHEMA", "public");
        assumeTrue(schema.matches("[A-Za-z_][A-Za-z0-9_]*"), "PostgreSQL test schema is invalid");
        PGSimpleDataSource dataSource = new PGSimpleDataSource();
        if (url.startsWith("jdbc:")) {
            dataSource.setURL(url);
        } else {
            URI parsed = URI.create(url);
            assumeTrue("postgresql".equals(parsed.getScheme()), "PostgreSQL URL is invalid");
            int port = parsed.getPort() < 0 ? 5432 : parsed.getPort();
            String database = parsed.getPath().replaceFirst("^/", "");
            dataSource.setServerNames(new String[] {parsed.getHost()});
            dataSource.setPortNumbers(new int[] {port});
            dataSource.setDatabaseName(database);
            if (parsed.getUserInfo() != null) {
                String[] credentials = parsed.getUserInfo().split(":", 2);
                dataSource.setUser(URLDecoder.decode(credentials[0], StandardCharsets.UTF_8));
                if (credentials.length == 2) {
                    dataSource.setPassword(URLDecoder.decode(credentials[1], StandardCharsets.UTF_8));
                }
            }
        }
        dataSource.setOptions("-c search_path=" + schema);
        return new PostgresStrictBudgetStore(dataSource);
    }

    private static Map<String, Object> vectors() throws IOException {
        Path directory = Path.of("").toAbsolutePath();
        while (directory != null) {
            Path candidate = directory.resolve("test-vectors/governance/postgres-strict-budget.json");
            if (Files.isRegularFile(candidate)) {
                return Json.parseObject(Files.readString(candidate));
            }
            directory = directory.getParent();
        }
        throw new IllegalStateException("could not locate PostgreSQL strict-budget test vectors");
    }

    private static String value(Map<String, Object> vector, String key) {
        return (String) vector.get(key);
    }
}
