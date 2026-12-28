package io.gavio.interceptors.reliability;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import io.gavio.Gateway;
import io.gavio.GavioException.ConfigurationException;
import io.gavio.GavioException.ProviderException;
import io.gavio.GavioException.RateLimitException;
import io.gavio.GavioException.ServerException;
import io.gavio.GavioException.TimeoutException;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.inspector.CaptureMode;
import io.gavio.inspector.InspectorConfig;
import io.gavio.inspector.InspectorEvent;
import io.gavio.interceptors.Executor;
import io.gavio.interceptors.InterceptorContext;
import io.gavio.json.Json;
import io.gavio.providers.ProviderAdapter;
import io.gavio.types.EndpointRegion;
import io.gavio.types.Message;
import io.gavio.types.Provider;
import io.gavio.types.TokenUsage;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import org.junit.jupiter.api.Test;

class PolicyRouterTest {

    @SuppressWarnings("unchecked")
    private static Map<String, Object> vectors() throws IOException {
        Path dir = Path.of("").toAbsolutePath();
        while (dir != null) {
            Path candidate = dir.resolve("test-vectors/routing/v4.1-policy-routing.json");
            if (Files.isRegularFile(candidate)) return Json.parseObject(Files.readString(candidate));
            dir = dir.getParent();
        }
        throw new IllegalStateException("could not locate routing vectors");
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> map(Object raw) { return (Map<String, Object>) raw; }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> list(Object raw) { return (List<Map<String, Object>>) raw; }

    private static GavioRequest request(String traceId) {
        return GavioRequest.builder()
                .message("user", "hello")
                .model("initial")
                .provider(Provider.MOCK)
                .traceId(traceId)
                .build();
    }

    @Test
    void matchesSharedWeightedSelectionVectors() throws IOException {
        for (Map<String, Object> vector : list(vectors().get("cases"))) {
            List<RouteCandidate> candidates = new ArrayList<>();
            for (Map<String, Object> route : list(vector.get("routes"))) {
                candidates.add(new RouteCandidate(
                        (String) route.get("routeId"), new TestAdapter(), "fixture", Set.of(),
                        ((Number) route.get("weight")).intValue(), 100, null));
            }
            PolicyRouter.WeightedSelection selection = PolicyRouter.weightedSelection(
                    (String) vector.get("seed"), (String) vector.get("requestKey"), candidates);
            assertEquals(vector.get("expectedHash"), String.format("%08x", selection.hash()));
            assertEquals(((Number) vector.get("expectedBucket")).longValue(), selection.bucket());
            assertEquals(vector.get("expectedRoute"), selection.routeId());
        }
    }

    @Test
    void gatewayDispatchesSelectedAdapterAndInspectorRecordsRoute() {
        TestAdapter first = new TestAdapter();
        TestAdapter second = new TestAdapter();
        PolicyRouter router = PolicyRouter.builder()
                .candidate(new RouteCandidate("first", first, "one"))
                .candidate(new RouteCandidate("second", second, "two"))
                .build();
        Gateway gateway = Gateway.builder()
                .adapter(first)
                .use(router)
                .inspect(InspectorConfig.builder()
                        .enabled(true).mode(CaptureMode.METADATA).startServer(false).build())
                .build();
        List<InspectorEvent> events = new ArrayList<>();
        gateway.inspector().bus().subscribe(events::add);
        GavioResponse response = gateway.complete(List.of(Message.of("user", "hello"))).join();
        assertEquals(1, first.calls.size() + second.calls.size());
        assertTrue(response.content().equals("mock:one") || response.content().equals("mock:two"));
        InspectorEvent start = events.stream()
                .filter(event -> event.type().equals("provider.call.start"))
                .findFirst().orElseThrow();
        assertEquals("weighted_hash_bucket", map(start.data().get("routing")).get("selectionReason"));
    }

    @Test
    void retriesTransientFailuresAndThenFallsBackButDoesNotFallbackOnAuth() {
        TestAdapter primary = new TestAdapter(new RateLimitException("limited", 429, null));
        TestAdapter fallback = new TestAdapter();
        PolicyRouter router = PolicyRouter.builder()
                .candidate(new RouteCandidate("a-primary", primary, "p", Set.of(), 1, 5, null))
                .candidate(new RouteCandidate("z-fallback", fallback, "f", Set.of(), 1, 1, null))
                .seed("retry-test")
                .maxAttemptsPerRoute(2)
                .build();
        GavioRequest req = request("trace-retry");
        InterceptorContext ctx = new InterceptorContext(req.traceId());
        Executor dispatch = rerouted -> {
            ProviderAdapter active = (ProviderAdapter) ctx.state().get(PolicyRouter.ACTIVE_ADAPTER_KEY);
            return active.complete(rerouted);
        };
        GavioResponse response = router.around(req, ctx, dispatch).join();
        assertEquals("mock:f", response.content());
        assertEquals(List.of("p", "p"), primary.calls);
        assertEquals(List.of("f"), fallback.calls);
        assertEquals(2, ctx.retryCount());

        TestAdapter unauthorized = new TestAdapter(new ProviderException("unauthorized", 401, null));
        TestAdapter untouched = new TestAdapter();
        PolicyRouter authRouter = PolicyRouter.builder()
                .candidate(new RouteCandidate("a-primary", unauthorized, "p"))
                .candidate(new RouteCandidate("z-fallback", untouched, "f"))
                .seed("auth-test")
                .build();
        GavioRequest authReq = request("trace-auth");
        InterceptorContext authCtx = new InterceptorContext(authReq.traceId());
        Executor authDispatch = rerouted -> ((ProviderAdapter) authCtx.state()
                .get(PolicyRouter.ACTIVE_ADAPTER_KEY)).complete(rerouted);
        assertThrows(ProviderException.class, () -> authRouter.around(authReq, authCtx, authDispatch).join());
        assertEquals(List.of("p"), unauthorized.calls);
        assertTrue(untouched.calls.isEmpty());
    }

    @Test
    void fallsBackAfterTimeoutAndServerFailures() {
        for (RuntimeException failure : List.of(
                new TimeoutException("timed out"), new ServerException("server error", 503, null))) {
            TestAdapter primary = new TestAdapter(failure);
            TestAdapter fallback = new TestAdapter();
            PolicyRouter router = PolicyRouter.builder()
                    .candidate(new RouteCandidate("a-primary", primary, "p"))
                    .candidate(new RouteCandidate("z-fallback", fallback, "f"))
                    .seed("retry-test")
                    .build();
            GavioRequest request = request("trace-retry");
            InterceptorContext ctx = new InterceptorContext(request.traceId());
            Executor dispatch = rerouted -> ((ProviderAdapter) ctx.state()
                    .get(PolicyRouter.ACTIVE_ADAPTER_KEY)).complete(rerouted);
            assertEquals("mock:f", router.around(request, ctx, dispatch).join().content());
            assertEquals(1, ctx.retryCount());
            assertEquals(Boolean.TRUE, map(ctx.retryCauses().get(0)).get("retrying"));
        }
    }

    @Test
    void unknownEstimatedCostCannotPassConfiguredRouteLimit() {
        TestAdapter adapter = new TestAdapter();
        PolicyRouter router = PolicyRouter.builder()
                .candidate(new RouteCandidate("unknown", adapter, "m"))
                .maxEstimatedCostUsd(0.01)
                .build();
        GavioRequest req = request("trace-budget");
        InterceptorContext ctx = new InterceptorContext(req.traceId());
        assertThrows(ConfigurationException.class, () -> router.around(req, ctx, ignored -> {
            throw new AssertionError("no route may dispatch");
        }));
        assertTrue(adapter.calls.isEmpty());
    }

    @Test
    void opensPerRouteCircuitAndExcludesItFromLaterRouting() {
        TestAdapter primary = new TestAdapter(new RateLimitException("limited", 429, null));
        TestAdapter fallback = new TestAdapter();
        PolicyRouter router = PolicyRouter.builder()
                .candidate(new RouteCandidate("a-primary", primary, "p"))
                .candidate(new RouteCandidate("z-fallback", fallback, "f"))
                .seed("retry-test")
                .circuitFailureThreshold(1)
                .build();
        GavioRequest request = request("trace-retry");
        InterceptorContext firstCtx = new InterceptorContext(request.traceId());
        Executor firstDispatch = rerouted -> ((ProviderAdapter) firstCtx.state()
                .get(PolicyRouter.ACTIVE_ADAPTER_KEY)).complete(rerouted);
        router.around(request, firstCtx, firstDispatch).join();
        InterceptorContext secondCtx = new InterceptorContext(request.traceId());
        Executor secondDispatch = rerouted -> ((ProviderAdapter) secondCtx.state()
                .get(PolicyRouter.ACTIVE_ADAPTER_KEY)).complete(rerouted);
        router.around(request, secondCtx, secondDispatch).join();
        assertEquals(List.of("p"), primary.calls);
        assertEquals(List.of("f", "f"), fallback.calls);
        assertTrue(list(map(secondCtx.state().get(PolicyRouter.ROUTING_DECISION_KEY)).get("excludedRoutes"))
                .contains(Map.of("routeId", "a-primary", "reason", "circuit_open")));
    }

    private static final class TestAdapter implements ProviderAdapter {
        private final List<String> calls = new ArrayList<>();
        private final RuntimeException failure;

        private TestAdapter() { this(null); }
        private TestAdapter(RuntimeException failure) { this.failure = failure; }
        @Override public String providerName() { return "mock"; }

        @Override
        public CompletableFuture<GavioResponse> complete(GavioRequest request) {
            calls.add(request.model());
            if (failure != null) return CompletableFuture.failedFuture(failure);
            return CompletableFuture.completedFuture(GavioResponse.builder()
                    .traceId(request.traceId())
                    .content("mock:" + request.model())
                    .model(request.model())
                    .provider(providerName())
                    .usage(new TokenUsage(1, 1))
                    .build());
        }

        @Override public CompletableFuture<Boolean> healthCheck() { return CompletableFuture.completedFuture(true); }

        @Override
        public List<EndpointRegion> endpointRegions() {
            return List.of(new EndpointRegion("eu-west", "eu"));
        }
    }
}
