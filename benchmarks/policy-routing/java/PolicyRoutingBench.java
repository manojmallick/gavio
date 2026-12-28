import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.GavioException.RateLimitException;
import io.gavio.interceptors.Executor;
import io.gavio.interceptors.InterceptorContext;
import io.gavio.interceptors.reliability.PolicyRouter;
import io.gavio.interceptors.reliability.RouteCandidate;
import io.gavio.providers.ProviderAdapter;
import io.gavio.types.EndpointRegion;
import io.gavio.types.Message;
import io.gavio.types.Provider;
import io.gavio.types.TokenUsage;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletableFuture;

public final class PolicyRoutingBench {
    private static final String SEED = "example-v4.1";
    private static final String KEY = "route-demo";

    public static void main(String[] args) {
        int iterations = Math.max(100, Integer.parseInt(System.getenv().getOrDefault("POLICY_ROUTING_ITERATIONS", "5000")));
        int warmup = 500;
        List<Map<String, Object>> results = List.of(measure(false, iterations, warmup), measure(true, iterations, warmup));
        Map<String, Object> output = new LinkedHashMap<>();
        output.put("benchmark", "gavio-policy-routing-local-v1");
        output.put("sdk", "java");
        output.put("java", System.getProperty("java.version"));
        output.put("platform", System.getProperty("os.name") + " " + System.getProperty("os.arch"));
        output.put("warmup", warmup);
        output.put("seed", SEED);
        output.put("requestKey", KEY);
        output.put("results", results);
        System.out.println(io.gavio.json.Json.write(output));
    }

    private static Map<String, Object> measure(boolean primaryFails, int iterations, int warmup) {
        FixtureAdapter primary = new FixtureAdapter(primaryFails);
        FixtureAdapter backup = new FixtureAdapter(false);
        FixtureAdapter expensive = new FixtureAdapter(false);
        PolicyRouter router = PolicyRouter.builder()
                .candidate(new RouteCandidate("backup", backup, "fixture-backup", Set.of("chat"), 1, 1, 0.015))
                .candidate(new RouteCandidate("primary", primary, "fixture-primary", Set.of("chat"), 3, 5, 0.010))
                .candidate(new RouteCandidate("expensive", expensive, "fixture-expensive", Set.of("chat"), 100, 10, 0.090))
                .requiredCapability("chat")
                .maxEstimatedCostUsd(0.020)
                .seed(SEED)
                .maxAttemptsPerRoute(1)
                .circuitFailureThreshold(iterations + warmup + 1)
                .build();
        GavioRequest request = GavioRequest.builder()
                .provider(Provider.MOCK)
                .model("fixture-primary")
                .message("user", "fixture")
                .traceId("policy-routing-benchmark")
                .metadata("routingKey", KEY)
                .residency("eu")
                .build();
        for (int index = 0; index < warmup; index++) run(router, request);
        long[] samples = new long[iterations];
        InterceptorContext lastContext = null;
        long totalStarted = System.nanoTime();
        for (int index = 0; index < iterations; index++) {
            long started = System.nanoTime();
            lastContext = run(router, request);
            samples[index] = System.nanoTime() - started;
        }
        long totalNanos = System.nanoTime() - totalStarted;
        java.util.Arrays.sort(samples);
        @SuppressWarnings("unchecked")
        Map<String, Object> decision = (Map<String, Object>) lastContext.state().get(PolicyRouter.ROUTING_DECISION_KEY);
        @SuppressWarnings("unchecked")
        List<?> attempts = (List<?>) decision.get("attempts");
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("case", primaryFails ? "rate-limit-fallback" : "weighted-primary-success");
        result.put("iterations", iterations);
        result.put("p50Us", roundMicros(samples[(int) Math.floor((iterations - 1) * 0.50)]));
        result.put("p95Us", roundMicros(samples[(int) Math.floor((iterations - 1) * 0.95)]));
        result.put("meanUs", roundMicros((double) totalNanos / iterations));
        result.put("requestsPerSecond", Math.round(iterations / (totalNanos / 1_000_000_000.0) * 100.0) / 100.0);
        result.put("selectedRoute", decision.get("selectedRoute"));
        result.put("attemptsPerRequest", attempts.size());
        result.put("retryCountPerRequest", lastContext.retryCount());
        result.put("excludedRoutes", decision.get("excludedRoutes"));
        result.put("adapterCalls", Map.of("primary", primary.calls, "backup", backup.calls));
        return result;
    }

    private static InterceptorContext run(PolicyRouter router, GavioRequest request) {
        InterceptorContext context = new InterceptorContext(request.traceId());
        Executor dispatch = rerouted -> ((ProviderAdapter) context.state()
                .get(PolicyRouter.ACTIVE_ADAPTER_KEY)).complete(rerouted);
        router.around(request, context, dispatch).join();
        return context;
    }

    private static double roundMicros(double nanos) {
        return Math.round(nanos / 1000.0 * 1000.0) / 1000.0;
    }

    private static final class FixtureAdapter implements ProviderAdapter {
        private final boolean fails;
        private int calls;
        FixtureAdapter(boolean fails) { this.fails = fails; }
        @Override public String providerName() { return "mock"; }
        @Override public CompletableFuture<GavioResponse> complete(GavioRequest request) {
            calls++;
            if (fails) return CompletableFuture.failedFuture(new RateLimitException("scripted 429", 429, null));
            return CompletableFuture.completedFuture(GavioResponse.builder()
                    .traceId(request.traceId()).content("ok").model(request.model()).provider(providerName())
                    .usage(new TokenUsage(1, 1)).build());
        }
        @Override public CompletableFuture<Boolean> healthCheck() { return CompletableFuture.completedFuture(true); }
        @Override public List<EndpointRegion> endpointRegions() { return List.of(new EndpointRegion("eu-west-fixture", "eu")); }
    }
}
