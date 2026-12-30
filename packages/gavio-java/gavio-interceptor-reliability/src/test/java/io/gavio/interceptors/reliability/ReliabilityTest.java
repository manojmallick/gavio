package io.gavio.interceptors.reliability;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import io.gavio.CancellationToken;
import io.gavio.GavioException.ProviderCancelledException;
import io.gavio.GavioException.ProviderUnavailableException;
import io.gavio.GavioException.RateLimitException;
import io.gavio.GavioException.ResidencyPolicyBlockedException;
import io.gavio.GavioException.ServerException;
import io.gavio.GavioException.TimeoutException;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.interceptors.Executor;
import io.gavio.interceptors.InterceptorContext;
import io.gavio.providers.MockProvider;
import io.gavio.providers.ProviderAdapter;
import io.gavio.types.EndpointRegion;
import io.gavio.types.Provider;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;

class ReliabilityTest {

    private static GavioRequest req() {
        return GavioRequest.builder().message("user", "hi").model("mock").provider(Provider.MOCK).build();
    }

    private static GavioResponse resp(String content) {
        return GavioResponse.builder().traceId("t").content(content).model("mock").provider("mock").build();
    }

    @Test
    void retrySucceedsAfterTransientFailures() {
        AtomicInteger attempts = new AtomicInteger();
        InterceptorContext ctx = new InterceptorContext("t");
        Executor flaky = request -> {
            if (attempts.incrementAndGet() < 3) {
                throw new ServerException("boom", 503, "req-" + attempts.get());
            }
            return CompletableFuture.completedFuture(resp("recovered"));
        };
        RetryInterceptor retry = RetryInterceptor.builder()
                .maxAttempts(3).baseDelayMs(1).jitter(false).build();
        GavioResponse out = retry.around(req(), ctx, flaky).join();
        assertEquals("recovered", out.content());
        assertEquals(3, attempts.get());
        assertEquals(2, ctx.retryCount());
        assertEquals(2, ctx.retryCauses().size());
        assertEquals(503, ctx.retryCauses().get(0).get("statusCode"));
        assertEquals("req-1", ctx.retryCauses().get(0).get("providerRequestId"));
        assertEquals(true, ctx.retryCauses().get(0).get("retrying"));
        assertEquals(1L, ctx.retryCauses().get(0).get("delayMs"));
    }

    @Test
    void retryExhaustsAndRaisesLastError() {
        InterceptorContext ctx = new InterceptorContext("t");
        Executor alwaysFail = request -> {
            throw new ServerException("nope", 503, "req-final");
        };
        RetryInterceptor retry = RetryInterceptor.builder()
                .maxAttempts(2).baseDelayMs(1).jitter(false).build();
        assertThrows(ServerException.class,
                () -> retry.around(req(), ctx, alwaysFail));
        assertEquals(false, ctx.retryCauses().get(1).get("retrying"));
        assertEquals("req-final", ctx.retryCauses().get(1).get("providerRequestId"));
    }

    @Test
    void retryDoesNotRetryNonTransient() {
        AtomicInteger attempts = new AtomicInteger();
        Executor failsHard = request -> {
            attempts.incrementAndGet();
            throw new IllegalStateException("permanent");
        };
        RetryInterceptor retry = RetryInterceptor.builder()
                .maxAttempts(5).baseDelayMs(1).jitter(false).build();
        assertThrows(IllegalStateException.class,
                () -> retry.around(req(), new InterceptorContext("t"), failsHard));
        assertEquals(1, attempts.get());
    }

    @Test
    void retryHonorsProviderDelayAndRecordsFeedback() {
        AtomicInteger attempts = new AtomicInteger();
        InterceptorContext ctx = new InterceptorContext("t");
        Executor provider = request -> {
            if (attempts.incrementAndGet() == 1) {
                throw new RateLimitException("limited", 429, "req-429", 1L);
            }
            return CompletableFuture.completedFuture(resp("recovered"));
        };
        RetryInterceptor retry = RetryInterceptor.builder()
                .maxAttempts(2).maxProviderDelayMs(1_000).jitter(false).build();

        GavioResponse out = retry.around(req(), ctx, provider).join();
        assertEquals("recovered", out.content());
        assertEquals(2, attempts.get());
        assertEquals(1L, ctx.retryCauses().get(0).get("providerRetryAfterMs"));
        assertEquals(1L, ctx.retryCauses().get(0).get("delayMs"));
    }

    @Test
    void retrySharesProviderCooldownWithLaterCallsInSameScope() throws Exception {
        AtomicInteger firstAttempts = new AtomicInteger();
        AtomicInteger secondAttempts = new AtomicInteger();
        InterceptorContext firstContext = new InterceptorContext("first");
        RetryInterceptor retry = RetryInterceptor.builder()
                .maxAttempts(2).maxProviderDelayMs(1_000).jitter(false).build();
        Executor firstProvider = request -> {
            if (firstAttempts.incrementAndGet() == 1) {
                throw new RateLimitException("limited", 429, null, 150L);
            }
            return CompletableFuture.completedFuture(resp("first recovered"));
        };
        CompletableFuture<GavioResponse> first = CompletableFuture.supplyAsync(
                () -> retry.around(req(), firstContext, firstProvider).join());

        long deadline = System.currentTimeMillis() + 2_000;
        while (firstContext.retryCauses().isEmpty() && System.currentTimeMillis() < deadline) {
            Thread.sleep(1);
        }
        assertEquals(1, firstContext.retryCauses().size());

        Executor secondProvider = request -> {
            secondAttempts.incrementAndGet();
            return CompletableFuture.completedFuture(resp("second recovered"));
        };
        CompletableFuture<GavioResponse> second = CompletableFuture.supplyAsync(
                () -> retry.around(req(), new InterceptorContext("second"), secondProvider).join());
        Thread.sleep(20);
        assertEquals(0, secondAttempts.get());
        assertEquals("first recovered", first.join().content());
        assertEquals("second recovered", second.join().content());
        assertEquals(2, firstAttempts.get());
        assertEquals(1, secondAttempts.get());
    }

    @Test
    void retryDoesNotRetryAboveProviderDelayCap() {
        AtomicInteger attempts = new AtomicInteger();
        RetryInterceptor retry = RetryInterceptor.builder()
                .maxAttempts(3).maxProviderDelayMs(100).jitter(false).build();
        assertThrows(RateLimitException.class, () -> retry.around(req(), new InterceptorContext("t"), request -> {
            attempts.incrementAndGet();
            throw new RateLimitException("wait longer", 429, null, 101L);
        }));
        assertEquals(1, attempts.get());
    }

    @Test
    void retryCancellationInterruptsProviderFeedbackWait() throws Exception {
        CancellationToken token = new CancellationToken();
        GavioRequest request = GavioRequest.builder()
                .message("user", "hi").model("mock").provider(Provider.MOCK)
                .cancellationToken(token).build();
        InterceptorContext ctx = new InterceptorContext("cancelled");
        AtomicInteger attempts = new AtomicInteger();
        RetryInterceptor retry = RetryInterceptor.builder()
                .maxAttempts(2).maxProviderDelayMs(10_000).jitter(false).build();
        CompletableFuture<GavioResponse> running = CompletableFuture.supplyAsync(() ->
                retry.around(request, ctx, ignored -> {
                    attempts.incrementAndGet();
                    throw new RateLimitException("limited", 429, null, 5_000L);
                }).join());
        long deadline = System.currentTimeMillis() + 2_000;
        while (ctx.retryCauses().isEmpty() && System.currentTimeMillis() < deadline) {
            Thread.sleep(1);
        }
        assertEquals(1, ctx.retryCauses().size());
        token.cancel();
        CompletionException failure = assertThrows(CompletionException.class, running::join);
        assertInstanceOf(ProviderCancelledException.class, failure.getCause());
        assertEquals(1, attempts.get());
    }

    @Test
    void timeoutPolicyRaises() {
        Executor slow = request -> CompletableFuture.supplyAsync(() -> {
            try {
                Thread.sleep(200);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
            return resp("late");
        });
        TimeoutPolicy policy = TimeoutPolicy.builder().timeoutSeconds(0.01).build();
        assertThrows(TimeoutException.class,
                () -> policy.around(req(), new InterceptorContext("t"), slow));
    }

    @Test
    void fallbackUsesSecondaryAdapter() {
        FallbackChain fallback = FallbackChain.builder()
                .fallback(MockProvider.withResponse("from-fallback"))
                .build();
        Executor primaryFails = request -> {
            throw new ProviderUnavailableException("down");
        };
        GavioResponse out = fallback.around(req(), new InterceptorContext("t"), primaryFails).join();
        assertEquals("from-fallback", out.content());
        assertEquals("mock", out.provider());
    }

    @Test
    void fallbackSkipsNonmatchingRegionAndUsesMatchingAdapter() {
        CountingAdapter denied = new CountingAdapter(List.of(new EndpointRegion("us-east-1", "us")), "bad");
        CountingAdapter allowed = new CountingAdapter(List.of(new EndpointRegion("eu-west-1", "eu")), "eu fallback");
        GavioRequest request = GavioRequest.builder()
                .message("user", "hi").residency("eu").build();
        Executor primaryFails = ignored -> {
            throw new ProviderUnavailableException("down");
        };

        GavioResponse out = new FallbackChain(List.of(denied, allowed))
                .around(request, new InterceptorContext(request.traceId()), primaryFails).join();

        assertEquals("eu fallback", out.content());
        assertEquals(0, denied.calls.get());
        assertEquals(1, allowed.calls.get());
    }

    @Test
    void fallbackFailsClosedWhenAllRegionsMismatch() {
        CountingAdapter denied = new CountingAdapter(List.of(new EndpointRegion("us-east-1", "us")), "bad");
        GavioRequest request = GavioRequest.builder()
                .message("user", "hi").residency("eu").build();
        Executor primaryFails = ignored -> {
            throw new ProviderUnavailableException("down");
        };

        assertThrows(ResidencyPolicyBlockedException.class, () -> new FallbackChain(List.of(denied))
                .around(request, new InterceptorContext(request.traceId()), primaryFails));
        assertEquals(0, denied.calls.get());
    }

    private static final class CountingAdapter implements ProviderAdapter {
        private final List<EndpointRegion> regions;
        private final String response;
        private final AtomicInteger calls = new AtomicInteger();

        private CountingAdapter(List<EndpointRegion> regions, String response) {
            this.regions = regions;
            this.response = response;
        }

        @Override
        public String providerName() {
            return "mock";
        }

        @Override
        public List<EndpointRegion> endpointRegions() {
            return regions;
        }

        @Override
        public CompletableFuture<GavioResponse> complete(GavioRequest request) {
            calls.incrementAndGet();
            return CompletableFuture.completedFuture(resp(response));
        }

        @Override
        public CompletableFuture<Boolean> healthCheck() {
            return CompletableFuture.completedFuture(true);
        }
    }

    @Test
    void fallbackChainRequiresAtLeastOne() {
        assertThrows(IllegalArgumentException.class, () -> new FallbackChain(List.of()));
    }

    @Test
    void retryFiredRecordedInContext() {
        InterceptorContext ctx = new InterceptorContext("t");
        Executor ok = request -> CompletableFuture.completedFuture(resp("ok"));
        RetryInterceptor.builder().maxAttempts(1).build().around(req(), ctx, ok).join();
        assertTrue(ctx.interceptorsFired().contains("retry"));
    }
}
