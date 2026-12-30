package io.gavio.interceptors.governance;

import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

import io.gavio.interceptors.governance.StrictBudgetStore.Limit;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import org.junit.jupiter.api.Test;

class PostgresStrictBudgetCrossSdkWorkerTest {
    @Test
    void participatesInTheSharedBudgetStartBarrier() throws Exception {
        String scope = System.getenv("GAVIO_TEST_SHARED_SCOPE");
        String barrierPath = System.getenv("GAVIO_TEST_BARRIER_DIR");
        assumeTrue(scope != null && !scope.isBlank(), "shared PostgreSQL scope is not set");
        assumeTrue(barrierPath != null && !barrierPath.isBlank(), "cross-SDK barrier path is not set");
        Path barrier = Path.of(barrierPath);
        Files.writeString(barrier.resolve("java.ready"), "ready");
        Instant deadline = Instant.now().plus(Duration.ofSeconds(30));
        while (!Files.exists(barrier.resolve("go"))) {
            if (Instant.now().isAfter(deadline)) {
                throw new IllegalStateException("cross-SDK PostgreSQL test barrier did not open");
            }
            Thread.sleep(10);
        }
        StrictBudgetStore.ReserveResult result = PostgresStrictBudgetStoreTest.store().reserve(
                "cross-java",
                List.of(new Limit(scope, "1.000000000000")),
                "0.400000000000");
        assertTrue("reserved".equals(result.reason()) || "cap_exceeded".equals(result.reason()));
    }
}
