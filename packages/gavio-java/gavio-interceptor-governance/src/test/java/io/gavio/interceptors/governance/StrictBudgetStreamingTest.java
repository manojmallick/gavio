package io.gavio.interceptors.governance;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import io.gavio.Gateway;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.interceptors.Executor;
import io.gavio.interceptors.ExecutorPolicy;
import io.gavio.interceptors.InterceptorContext;
import io.gavio.providers.StreamBuffer;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;

class StrictBudgetStreamingTest {

    @Test
    void streamReservesAndSettlesButExcludesOtherExecutorPolicies() {
        InMemoryStrictBudgetStore store = new InMemoryStrictBudgetStore();
        AtomicInteger unrelatedPolicyCalls = new AtomicInteger();
        ExecutorPolicy unrelated = new ExecutorPolicy() {
            @Override
            public String name() {
                return "stream-retry-policy";
            }

            @Override
            public CompletableFuture<GavioResponse> around(
                    GavioRequest request, InterceptorContext ctx, Executor callNext) {
                unrelatedPolicyCalls.incrementAndGet();
                return callNext.execute(request);
            }
        };
        StrictBudgetPolicy strict = StrictBudgetPolicy.builder("stream-test")
                .resolveAdmission((request, context) -> new StrictBudgetPolicy.Admission(
                        List.of(new StrictBudgetStore.Limit("stream-tenant", "1.00")), "0.30"))
                .resolveActualUsd((request, response) -> "0.20")
                .store(store)
                .build();
        Gateway gateway = Gateway.builder().devMode(true).use(unrelated).use(strict).build();
        String content = StreamBuffer.collect(gateway.stream(GavioRequest.builder()
                .message("user", "stream once")
                .model("mock")
                .build())).join().text();

        assertTrue(content.contains("stream once"));
        assertEquals(0, unrelatedPolicyCalls.get());
        assertEquals("0.200000000000", store.totals("stream-tenant").settledUsd());
        assertEquals("0.000000000000", store.totals("stream-tenant").reservedUsd());
    }
}
