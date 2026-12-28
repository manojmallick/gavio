import io.gavio.Gateway;
import io.gavio.GavioException.RateLimitException;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.inspector.CaptureMode;
import io.gavio.inspector.InspectorConfig;
import io.gavio.inspector.InspectorEvent;
import io.gavio.interceptors.reliability.PolicyRouter;
import io.gavio.interceptors.reliability.RouteCandidate;
import io.gavio.providers.ProviderAdapter;
import io.gavio.types.EndpointRegion;
import io.gavio.types.Message;
import io.gavio.types.TokenUsage;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletableFuture;

public final class PolicyRoutingDemo {

    public static void main(String[] args) {
        FixtureAdapter primary = new FixtureAdapter(true);
        FixtureAdapter backup = new FixtureAdapter(false);
        FixtureAdapter expensive = new FixtureAdapter(false);
        PolicyRouter router = PolicyRouter.builder()
                .candidate(new RouteCandidate("backup", backup, "fixture-backup", Set.of("chat"), 1, 1, 0.015))
                .candidate(new RouteCandidate("primary", primary, "fixture-primary", Set.of("chat"), 3, 5, 0.010))
                .candidate(new RouteCandidate("expensive", expensive, "fixture-expensive", Set.of("chat"), 100, 10, 0.090))
                .requiredCapability("chat")
                .maxEstimatedCostUsd(0.020)
                .seed("example-v4.1")
                .maxAttemptsPerRoute(1)
                .build();
        Gateway gateway = Gateway.builder()
                .adapter(primary)
                .model("fixture-primary")
                .use(router)
                .inspect(InspectorConfig.builder().enabled(true).mode(CaptureMode.METADATA).startServer(false).build())
                .build();
        List<InspectorEvent> events = new ArrayList<>();
        gateway.inspector().bus().subscribe(events::add);
        GavioResponse response = gateway.complete(GavioRequest.builder()
                .model("fixture-primary")
                .message("user", "Route this scripted request.")
                .metadata("routingKey", "route-demo")
                .residency("eu")
                .build()).join();
        InspectorEvent end = events.stream()
                .filter(event -> event.type().equals("trace.end"))
                .findFirst().orElseThrow();
        List<Map<String, Object>> attempts = events.stream()
                .filter(event -> event.type().equals("provider.call.start"))
                .map(event -> (Map<String, Object>) event.data().get("routing"))
                .toList();
        System.out.println(io.gavio.json.Json.write(Map.of(
                "provider", response.provider(),
                "model", response.model(),
                "content", response.content(),
                "retryCount", end.data().getOrDefault("retryCount", 0),
                "routing", end.data().get("routing"),
                "providerAttempts", attempts)));
    }

    private static final class FixtureAdapter implements ProviderAdapter {
        private final boolean fails;

        private FixtureAdapter(boolean fails) { this.fails = fails; }
        @Override public String providerName() { return "openai"; }

        @Override
        public CompletableFuture<GavioResponse> complete(GavioRequest request) {
            if (fails) return CompletableFuture.failedFuture(new RateLimitException("scripted 429 response", 429, null));
            return CompletableFuture.completedFuture(GavioResponse.builder()
                    .traceId(request.traceId())
                    .content("The backup route completed the scripted request.")
                    .model(request.model())
                    .provider(providerName())
                    .modelVersion(request.model())
                    .usage(new TokenUsage(21, 9))
                    .latencyMs(1)
                    .metadata("usageBasis", "provider-reported")
                    .build());
        }

        @Override public CompletableFuture<Boolean> healthCheck() { return CompletableFuture.completedFuture(true); }
        @Override public List<EndpointRegion> endpointRegions() { return List.of(new EndpointRegion("eu-west-fixture", "eu")); }
    }
}
