package io.gavio.interceptors.governance;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.interceptors.InterceptorContext;
import io.gavio.interceptors.governance.StrictBudgetStore.Limit;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class FileStrictBudgetStoreTest {
    private static final List<Limit> LIMITS = List.of(new Limit("tenant:acme", "1.000000000000"));

    @Test
    void reportsLockWaitAfterAcquisitionForDiagnostics(@TempDir Path directory) {
        List<Double> lockWaitUs = new ArrayList<>();
        FileStrictBudgetStore store = new FileStrictBudgetStore(
                directory.resolve("budget.journal"), 5_000, lockWaitUs::add);

        assertTrue(store.reserve("observed", LIMITS, "0.30").accepted());
        assertEquals("settled", store.settle("observed", "0.20").status());
        assertEquals("0.200000000000", store.totals("tenant:acme").settledUsd());

        assertEquals(3, lockWaitUs.size());
        assertTrue(lockWaitUs.stream().allMatch(wait -> Double.isFinite(wait) && wait >= 0));
    }

    @Test
    void recoversHoldsSettlementsDenialsAndIdempotencyAcrossInstances(@TempDir Path directory) {
        Path path = directory.resolve("budget.journal");
        FileStrictBudgetStore first = new FileStrictBudgetStore(path);
        assertTrue(first.reserve("restart-hold", LIMITS, "0.30").accepted());
        assertEquals("cap_exceeded", first.reserve("restart-denied", LIMITS, "0.80").reason());
        assertTrue(first.reserve("restart-release", LIMITS, "0.10").accepted());
        assertTrue(first.release("restart-release"));

        FileStrictBudgetStore afterRestart = new FileStrictBudgetStore(path);
        assertEquals("0.300000000000", afterRestart.totals("tenant:acme").reservedUsd());
        assertEquals("reserved", afterRestart.reservation("restart-hold").status());
        assertEquals("denied", afterRestart.reservation("restart-denied").status());
        assertEquals("released", afterRestart.reservation("restart-release").status());
        assertEquals("settled", new FileStrictBudgetStore(path).settle("restart-hold", "0.20").status());
        assertTrue(new FileStrictBudgetStore(path).settle("restart-hold", "0.20").replayed());
        assertEquals("reservation_id_reused", new FileStrictBudgetStore(path)
                .reserve("restart-hold", LIMITS, "0.30").reason());
        assertEquals("0.200000000000", new FileStrictBudgetStore(path).totals("tenant:acme").settledUsd());
    }

    @Test
    void writesSharedSdkFormatAndRepairsIncompleteTail(@TempDir Path directory) throws IOException {
        Path path = directory.resolve("budget.journal");
        FileStrictBudgetStore store = new FileStrictBudgetStore(path);
        assertTrue(store.reserve("fixture-1", LIMITS, "0.30").accepted());
        store.settle("fixture-1", "0.20");
        String expected = "GAVIO-STRICT-BUDGET\t1\treserved\tZml4dHVyZS0x\t0.300000000000\t-\t-\t1\tdGVuYW50OmFjbWU\t1.000000000000\n"
                + "GAVIO-STRICT-BUDGET\t1\tsettled\tZml4dHVyZS0x\t0.300000000000\t0.200000000000\t-\t1\tdGVuYW50OmFjbWU\t1.000000000000\n";
        assertEquals(expected, Files.readString(path, StandardCharsets.UTF_8));
        Files.writeString(path, "unfinished-record", StandardCharsets.UTF_8, StandardOpenOption.APPEND);
        assertEquals("0.200000000000", new FileStrictBudgetStore(path).totals("tenant:acme").settledUsd());
        assertEquals(expected, Files.readString(path, StandardCharsets.UTF_8));
    }

    @Test
    void keepsDeniedMultiScopeReservationsAtomicAcrossReplay(@TempDir Path directory) {
        Path path = directory.resolve("multi-scope.journal");
        FileStrictBudgetStore store = new FileStrictBudgetStore(path);
        assertTrue(store.reserve("feature-occupant", List.of(new Limit("feature", "0.80")), "0.80").accepted());
        StrictBudgetStore.ReserveResult result = store.reserve("multi-denied", List.of(
                new Limit("tenant", "1.00"),
                new Limit("feature", "1.00"),
                new Limit("task", "1.00")), "0.30");
        assertFalse(result.accepted());
        assertEquals("feature", result.scope());
        FileStrictBudgetStore reopened = new FileStrictBudgetStore(path);
        assertEquals("0.000000000000", reopened.totals("tenant").reservedUsd());
        assertEquals("0.000000000000", reopened.totals("task").reservedUsd());
        assertEquals("0.800000000000", reopened.totals("feature").reservedUsd());
        assertEquals("denied", reopened.reservation("multi-denied").status());
    }

    @Test
    void serializesSeparateInstancesAndFailsClosedOnStaleLock(@TempDir Path directory) throws Exception {
        Path path = directory.resolve("concurrent.journal");
        var executor = Executors.newFixedThreadPool(8);
        CountDownLatch start = new CountDownLatch(1);
        try {
            List<CompletableFuture<StrictBudgetStore.ReserveResult>> futures = new ArrayList<>();
            for (int index = 0; index < 8; index++) {
                int attempt = index;
                futures.add(CompletableFuture.supplyAsync(() -> {
                    try {
                        start.await();
                    } catch (InterruptedException error) {
                        Thread.currentThread().interrupt();
                        throw new RuntimeException(error);
                    }
                    return new FileStrictBudgetStore(path).reserve("attempt-" + attempt, LIMITS, "0.30");
                }, executor));
            }
            start.countDown();
            assertEquals(3, futures.stream().map(CompletableFuture::join).filter(StrictBudgetStore.ReserveResult::accepted).count());
            assertEquals("0.900000000000", new FileStrictBudgetStore(path).totals("tenant:acme").reservedUsd());
        } finally {
            executor.shutdownNow();
        }

        Path stalePath = directory.resolve("stale.journal");
        Files.createDirectory(Path.of(stalePath + ".lock"));
        FileStrictBudgetStore stale = new FileStrictBudgetStore(stalePath, 20);
        IllegalStateException error = assertThrows(IllegalStateException.class,
                () -> stale.reserve("blocked", LIMITS, "0.30"));
        assertTrue(error.getMessage().contains("verify no owner is active before removing a stale lock"));
        assertFalse(Files.exists(stalePath));
    }

    @Test
    void fileStoreWorksBehindPolicyForPostDispatchSettlement(@TempDir Path directory) {
        Path path = directory.resolve("policy.journal");
        FileStrictBudgetStore store = new FileStrictBudgetStore(path);
        StrictBudgetPolicy policy = StrictBudgetPolicy.builder("file-policy")
                .resolveAdmission((request, context) -> new StrictBudgetPolicy.Admission(LIMITS, "0.30"))
                .resolveActualUsd((request, response) -> "0.20")
                .store(store)
                .build();
        GavioRequest request = GavioRequest.builder()
                .message("user", "synthetic")
                .model("mock")
                .traceId("trace-file-policy")
                .build();
        InterceptorContext context = InterceptorContext.fromRequest(request, false);
        policy.around(request, context, ignored -> {
            context.state().put("gavio:provider-dispatch-count", 1);
            return CompletableFuture.completedFuture(GavioResponse.builder()
                    .traceId(request.traceId())
                    .content("ok")
                    .model("mock")
                    .provider("mock")
                    .build());
        }).join();
        StrictBudgetStore.Totals totals = new FileStrictBudgetStore(path).totals("tenant:acme");
        assertEquals("0.200000000000", totals.settledUsd());
        assertEquals("0.000000000000", totals.reservedUsd());
    }
}
