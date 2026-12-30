package io.gavio.interceptors.governance;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import io.gavio.Gateway;
import io.gavio.GavioException.BudgetExceededException;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.interceptors.Executor;
import io.gavio.interceptors.ExecutorPolicy;
import io.gavio.interceptors.InterceptorContext;
import io.gavio.providers.MockProvider;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.Test;

class StrictBudgetPolicyTest {
    private static final List<StrictBudgetStore.Limit> LIMITS =
            List.of(new StrictBudgetStore.Limit("tenant:acme", "1.000000000000"));

    @Test
    void serialReferenceMatchesOneHundredSchedulesAtEachWorkerCount() {
        String[] reservedByAdmissions = {
            "0.000000000000", "0.300000000000", "0.600000000000", "0.900000000000"
        };
        String[] settledByAdmissions = {
            "0.000000000000", "0.200000000000", "0.400000000000", "0.600000000000"
        };
        var executor = Executors.newFixedThreadPool(32);
        int schedules = 0;
        try {
            for (int workers : List.of(1, 8, 32)) {
                for (int schedule = 0; schedule < 100; schedule++) {
                    final int scheduleIndex = schedule;
                    InMemoryStrictBudgetStore store = new InMemoryStrictBudgetStore();
                    CyclicBarrier barrier = new CyclicBarrier(workers);
                    List<CompletableFuture<Map.Entry<String, StrictBudgetStore.ReserveResult>>> futures =
                            new ArrayList<>();
                    for (int index = 0; index < workers; index++) {
                        final int attempt = index;
                        futures.add(CompletableFuture.supplyAsync(() -> {
                            try {
                                barrier.await();
                            } catch (Exception error) {
                                if (error instanceof InterruptedException) Thread.currentThread().interrupt();
                                throw new RuntimeException(error);
                            }
                            String id = "w" + workers + "-s" + scheduleIndex + "-a" + attempt;
                            return Map.entry(id, store.reserve(id, LIMITS, "0.30"));
                        }, executor));
                    }
                    List<Map.Entry<String, StrictBudgetStore.ReserveResult>> results =
                            futures.stream().map(CompletableFuture::join).toList();
                    List<String> admitted = results.stream()
                            .filter(entry -> entry.getValue().accepted())
                            .map(Map.Entry::getKey)
                            .toList();
                    int expectedAdmitted = Math.min(workers, 3);
                    assertEquals(expectedAdmitted, admitted.size());
                    assertEquals(reservedByAdmissions[expectedAdmitted], store.totals("tenant:acme").reservedUsd());
                    for (String id : admitted) store.settle(id, "0.20");
                    assertEquals(settledByAdmissions[expectedAdmitted], store.totals("tenant:acme").settledUsd());
                    assertTrue(store.reserve("post-settle-" + workers + "-" + scheduleIndex, LIMITS, "0.30").accepted());
                    schedules++;
                }
            }
        } finally {
            executor.shutdownNow();
        }
        assertEquals(300, schedules);
    }

    @Test
    void synchronizedAdmissionAllowsThreeOfEightAndReleasesSettledHolds() throws Exception {
        InMemoryStrictBudgetStore store = new InMemoryStrictBudgetStore();
        var executor = Executors.newFixedThreadPool(8);
        CountDownLatch start = new CountDownLatch(1);
        try {
            List<CompletableFuture<StrictBudgetStore.ReserveResult>> futures = new ArrayList<>();
            for (int i = 0; i < 8; i++) {
                final int attempt = i;
                futures.add(CompletableFuture.supplyAsync(() -> {
                    try {
                        start.await();
                    } catch (InterruptedException error) {
                        Thread.currentThread().interrupt();
                        throw new RuntimeException(error);
                    }
                    return store.reserve("attempt-" + attempt, LIMITS, "0.30");
                }, executor));
            }
            start.countDown();
            List<String> acceptedIds = new ArrayList<>();
            for (int i = 0; i < futures.size(); i++) {
                if (futures.get(i).join().accepted()) acceptedIds.add("attempt-" + i);
            }
            assertEquals(3, acceptedIds.size());
            assertEquals("0.900000000000", store.totals("tenant:acme").reservedUsd());
            for (String reservationId : acceptedIds) store.settle(reservationId, "0.20");
            assertEquals("0.600000000000", store.totals("tenant:acme").settledUsd());
            assertTrue(store.reserve("attempt-8", LIMITS, "0.30").accepted());
        } finally {
            executor.shutdownNow();
        }
    }

    @Test
    void exactBoundaryMultiScopeAtomicityOverageAndSettlementReplay() {
        InMemoryStrictBudgetStore store = new InMemoryStrictBudgetStore();
        assertTrue(store.reserve("at-boundary", List.of(new StrictBudgetStore.Limit("global", "0.30")), "0.30").accepted());
        StrictBudgetStore.ReserveResult over = store.reserve(
                "over-boundary", List.of(new StrictBudgetStore.Limit("global", "0.30")), "0.000000000001");
        assertFalse(over.accepted());
        assertEquals("global", over.scope());

        List<StrictBudgetStore.Limit> multi = List.of(
                new StrictBudgetStore.Limit("tenant:acme", "0.50"),
                new StrictBudgetStore.Limit("feature:search", "0.30"));
        assertTrue(store.reserve("multi-1", multi, "0.30").accepted());
        StrictBudgetStore.ReserveResult denied = store.reserve("multi-2", multi, "0.01");
        assertFalse(denied.accepted());
        assertEquals("feature:search", denied.scope());
        assertEquals("0.300000000000", store.totals("tenant:acme").reservedUsd());
        StrictBudgetStore.SettlementResult breach = store.settle("multi-1", "0.35");
        assertEquals("breached", breach.status());
        assertEquals("0.050000000000", breach.overageUsd());
        assertEquals("0.350000000000", store.totals("feature:search").settledUsd());
        assertEquals("reservation_id_reused", store.reserve("multi-1", multi, "0.30").reason());
        assertTrue(store.settle("multi-1", "0.35").replayed());
        assertThrows(IllegalArgumentException.class, () -> store.settle("multi-1", "0.36"));
    }

    @Test
    void pendingHoldsStayInOriginalWindowAndStoresAreIsolated() {
        InMemoryStrictBudgetStore store = new InMemoryStrictBudgetStore();
        List<StrictBudgetStore.Limit> oldWindow =
                List.of(new StrictBudgetStore.Limit("tenant:acme|2026-12-25", "1.00"));
        List<StrictBudgetStore.Limit> newWindow =
                List.of(new StrictBudgetStore.Limit("tenant:acme|2026-12-26", "1.00"));
        store.reserve("old-window", oldWindow, "0.30");
        store.reserve("new-window", newWindow, "0.30");
        store.settle("old-window", "0.20");
        assertEquals("0.200000000000", store.totals("tenant:acme|2026-12-25").settledUsd());
        assertEquals("0.300000000000", store.totals("tenant:acme|2026-12-26").reservedUsd());
        InMemoryStrictBudgetStore isolated = new InMemoryStrictBudgetStore();
        assertTrue(isolated.reserve("separate-worker",
                List.of(new StrictBudgetStore.Limit("tenant:acme", "0.30")), "0.30").accepted());
    }

    @Test
    void policyReleasesWithoutDispatchAndRetainsUnknownUsageAfterDispatch() {
        InMemoryStrictBudgetStore store = new InMemoryStrictBudgetStore();
        StrictBudgetPolicy policy = policy(store, (request, response) -> null);
        GavioRequest request = request("trace-no-dispatch");
        InterceptorContext ctx = InterceptorContext.fromRequest(request, false);
        GavioResponse response = policy.around(request, ctx, ignored -> CompletableFuture.completedFuture(response("trace-no-dispatch"))).join();
        assertEquals("ok", response.content());
        assertEquals("released", store.reservation("strict-demo:trace-no-dispatch:1").status());

        InMemoryStrictBudgetStore unknownStore = new InMemoryStrictBudgetStore();
        StrictBudgetPolicy unknown = policy(unknownStore, (req, res) -> null);
        GavioRequest unknownRequest = request("trace-unknown");
        InterceptorContext unknownCtx = InterceptorContext.fromRequest(unknownRequest, false);
        unknown.around(unknownRequest, unknownCtx, ignored -> {
            unknownCtx.state().put("gavio:provider-dispatch-count", 1);
            return CompletableFuture.completedFuture(response("trace-unknown"));
        }).join();
        assertEquals("0.300000000000", unknownStore.totals("tenant:acme").reservedUsd());
    }

    @Test
    void policyBlocksCapOverflowAndSettlesKnownActualCost() {
        InMemoryStrictBudgetStore store = new InMemoryStrictBudgetStore();
        store.reserve("occupy", LIMITS, "0.8");
        StrictBudgetPolicy blocked = policy(store, (request, response) -> "0.2");
        GavioRequest request = request("trace-blocked");
        InterceptorContext ctx = InterceptorContext.fromRequest(request, false);
        CompletionException error = assertThrows(CompletionException.class,
                () -> blocked.around(request, ctx, ignored -> CompletableFuture.completedFuture(response("trace-blocked"))).join());
        assertInstanceOf(BudgetExceededException.class, error.getCause());

        InMemoryStrictBudgetStore settledStore = new InMemoryStrictBudgetStore();
        StrictBudgetPolicy settled = policy(settledStore, (req, res) -> "0.20");
        GavioRequest settledRequest = request("trace-settled");
        InterceptorContext settledCtx = InterceptorContext.fromRequest(settledRequest, false);
        settled.around(settledRequest, settledCtx, ignored -> {
            settledCtx.state().put("gavio:provider-dispatch-count", 1);
            return CompletableFuture.completedFuture(response("trace-settled"));
        }).join();
        assertEquals("0.200000000000", settledStore.totals("tenant:acme").settledUsd());
        assertEquals("0.000000000000", settledStore.totals("tenant:acme").reservedUsd());
    }

    @Test
    void policyBlocksBeforeDispatchWhenNoOperationBoundCanBeProved() {
        StrictBudgetPolicy policy = StrictBudgetPolicy.builder("strict-demo")
                .resolveAdmission((request, context) -> {
                    throw new IllegalArgumentException("unknown model has no bound");
                })
                .resolveActualUsd((request, response) -> "0")
                .build();
        GavioRequest request = request("trace-unbounded");
        InterceptorContext ctx = InterceptorContext.fromRequest(request, false);
        AtomicReference<Boolean> dispatched = new AtomicReference<>(false);
        CompletionException error = assertThrows(CompletionException.class,
                () -> policy.around(request, ctx, ignored -> {
                    dispatched.set(true);
                    return CompletableFuture.completedFuture(response("trace-unbounded"));
                }).join());
        assertInstanceOf(BudgetExceededException.class, error.getCause());
        assertFalse(dispatched.get());
    }

    @Test
    void gatewayPlacesStrictReservationInsideRouteChangingPolicies() {
        InMemoryStrictBudgetStore store = new InMemoryStrictBudgetStore();
        AtomicReference<String> assessedModel = new AtomicReference<>();
        StrictBudgetPolicy strict = StrictBudgetPolicy.builder("strict-demo")
                .resolveAdmission((request, context) -> {
                    assessedModel.set(request.model());
                    return new StrictBudgetPolicy.Admission(LIMITS, "0.30");
                })
                .resolveActualUsd((request, response) -> "0.20")
                .store(store)
                .build();
        ExecutorPolicy route = new ExecutorPolicy() {
            @Override
            public String name() {
                return "route-test";
            }

            @Override
            public CompletableFuture<GavioResponse> around(
                    GavioRequest request, InterceptorContext context, Executor callNext) {
                return callNext.execute(request.withModel("mock-1"));
            }
        };
        Gateway gateway = Gateway.builder()
                .adapter(new MockProvider("strict-test"))
                .model("mock")
                .use(strict)
                .use(route)
                .build();
        gateway.complete(request("trace-route")).join();
        assertEquals("mock-1", assessedModel.get());
        assertEquals("0.200000000000", store.totals("tenant:acme").settledUsd());
    }

    @Test
    void storeFailuresFailClosedBeforeDispatchAndKeepPostDispatchResponse() {
        StrictBudgetStore unavailable = failingStore(new InMemoryStrictBudgetStore(), true, false, false);
        StrictBudgetPolicy blocked = policy(unavailable, (request, response) -> "0.20");
        GavioRequest request = request("trace-store-down");
        InterceptorContext ctx = InterceptorContext.fromRequest(request, false);
        AtomicReference<Boolean> dispatched = new AtomicReference<>(false);
        CompletionException error = assertThrows(CompletionException.class,
                () -> blocked.around(request, ctx, ignored -> {
                    dispatched.set(true);
                    return CompletableFuture.completedFuture(response("trace-store-down"));
                }).join());
        assertInstanceOf(BudgetExceededException.class, error.getCause());
        assertFalse(dispatched.get());

        InMemoryStrictBudgetStore delegate = new InMemoryStrictBudgetStore();
        StrictBudgetStore settlementUnavailable = failingStore(delegate, false, true, false);
        StrictBudgetPolicy policy = policy(settlementUnavailable, (req, res) -> "0.20");
        GavioRequest dispatchedRequest = request("trace-settlement-down");
        InterceptorContext dispatchedCtx = InterceptorContext.fromRequest(dispatchedRequest, false);
        GavioResponse result = policy.around(dispatchedRequest, dispatchedCtx, ignored -> {
            dispatchedCtx.state().put("gavio:provider-dispatch-count", 1);
            return CompletableFuture.completedFuture(response("trace-settlement-down"));
        }).join();
        assertEquals("ok", result.content());
        assertEquals("0.300000000000", delegate.totals("tenant:acme").reservedUsd());

        InMemoryStrictBudgetStore releaseDelegate = new InMemoryStrictBudgetStore();
        StrictBudgetStore releaseUnavailable = failingStore(releaseDelegate, false, false, true);
        StrictBudgetPolicy releasePolicy = policy(releaseUnavailable, (req, res) -> "0");
        GavioRequest releaseRequest = request("trace-release-down");
        InterceptorContext releaseContext = InterceptorContext.fromRequest(releaseRequest, false);
        GavioResponse releaseResult = releasePolicy.around(
                releaseRequest,
                releaseContext,
                ignored -> CompletableFuture.completedFuture(response("trace-release-down")))
                .join();
        assertEquals("ok", releaseResult.content());
        assertEquals("0.300000000000", releaseDelegate.totals("tenant:acme").reservedUsd());
    }

    @Test
    void filePolicyKeepsUnknownDispatchedUsageHeldAfterReopen() throws Exception {
        Path directory = Files.createTempDirectory("gavio-strict-budget-unknown-");
        Path path = directory.resolve("unknown-policy.journal");
        try {
            FileStrictBudgetStore store = new FileStrictBudgetStore(path);
            StrictBudgetPolicy policy = StrictBudgetPolicy.builder("file-policy")
                    .resolveAdmission((req, ctx) -> new StrictBudgetPolicy.Admission(LIMITS, "0.30"))
                    .resolveActualUsd((req, res) -> null)
                    .store(store)
                    .build();
            GavioRequest request = request("trace-file-unknown");
            InterceptorContext context = InterceptorContext.fromRequest(request, false);
            policy.around(request, context, ignored -> {
                context.state().put("gavio:provider-dispatch-count", 1);
                return CompletableFuture.completedFuture(response(request.traceId()));
            }).join();

            FileStrictBudgetStore reopened = new FileStrictBudgetStore(path);
            assertEquals("reserved", reopened.reservation("file-policy:trace-file-unknown:1").status());
            assertEquals("0.300000000000", reopened.totals("tenant:acme").reservedUsd());
        } finally {
            Files.deleteIfExists(path);
            Files.deleteIfExists(Path.of(path + ".lock"));
            Files.deleteIfExists(directory);
        }
    }

    private static StrictBudgetPolicy policy(
            StrictBudgetStore store, StrictBudgetPolicy.ActualUsdResolver actualResolver) {
        return StrictBudgetPolicy.builder("strict-demo")
                .resolveAdmission((request, context) -> new StrictBudgetPolicy.Admission(LIMITS, "0.30"))
                .resolveActualUsd(actualResolver)
                .store(store)
                .build();
    }

    private static StrictBudgetStore failingStore(
            StrictBudgetStore delegate,
            boolean reserveFailure,
            boolean settleFailure,
            boolean releaseFailure) {
        return new StrictBudgetStore() {
            @Override
            public ReserveResult reserve(String id, List<Limit> limits, String upperBound) {
                if (reserveFailure) throw new IllegalStateException("store offline");
                return delegate.reserve(id, limits, upperBound);
            }

            @Override
            public boolean release(String id) {
                if (releaseFailure) throw new IllegalStateException("release unavailable");
                return delegate.release(id);
            }

            @Override
            public SettlementResult settle(String id, String actual) {
                if (settleFailure) throw new IllegalStateException("settlement unavailable");
                return delegate.settle(id, actual);
            }

            @Override
            public Totals totals(String scope) {
                return delegate.totals(scope);
            }

            @Override
            public ReservationRecord reservation(String id) {
                return delegate.reservation(id);
            }
        };
    }

    private static GavioRequest request(String traceId) {
        return GavioRequest.builder().message("user", "synthetic").model("mock").traceId(traceId).build();
    }

    private static GavioResponse response(String traceId) {
        return GavioResponse.builder()
                .traceId(traceId)
                .content("ok")
                .model("mock")
                .provider("mock")
                .build();
    }
}
