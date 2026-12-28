package io.gavio.interceptors.reliability;

import io.gavio.GavioException.ConfigurationException;
import io.gavio.GavioException.ProviderException;
import io.gavio.GavioException.ProviderUnavailableException;
import io.gavio.GavioException.RateLimitException;
import io.gavio.GavioException.ServerException;
import io.gavio.GavioException.TimeoutException;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.interceptors.Executor;
import io.gavio.interceptors.ExecutorPolicy;
import io.gavio.interceptors.InterceptorContext;
import io.gavio.providers.ProviderAdapter;
import io.gavio.residency.ResidencyPolicy;
import io.gavio.types.Provider;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;

/** Deterministic capability, residency and estimated-cost routing. */
public final class PolicyRouter implements ExecutorPolicy {

    public static final String ACTIVE_ADAPTER_KEY = "gavio:active-provider-adapter";
    public static final String ROUTING_DECISION_KEY = "gavio:routing-decision";

    private final List<RouteCandidate> candidates;
    private final Set<String> requiredCapabilities;
    private final Double maxEstimatedCostUsd;
    private final String seed;
    private final int maxAttemptsPerRoute;
    private final int circuitFailureThreshold;
    private final long circuitResetAfterMs;
    private final Map<String, Circuit> circuits = new HashMap<>();

    private PolicyRouter(Builder builder) {
        if (builder.candidates.isEmpty()) {
            throw new IllegalArgumentException("PolicyRouter requires at least one route candidate");
        }
        Set<String> ids = new HashSet<>();
        for (RouteCandidate candidate : builder.candidates) {
            if (!ids.add(candidate.routeId())) {
                throw new IllegalArgumentException("routeId values must be unique");
            }
        }
        if (builder.maxEstimatedCostUsd != null
                && (!Double.isFinite(builder.maxEstimatedCostUsd) || builder.maxEstimatedCostUsd < 0)) {
            throw new IllegalArgumentException("maxEstimatedCostUsd must be a finite non-negative number");
        }
        if (builder.maxAttemptsPerRoute < 1) {
            throw new IllegalArgumentException("maxAttemptsPerRoute must be >= 1");
        }
        if (builder.circuitFailureThreshold < 1) {
            throw new IllegalArgumentException("circuitFailureThreshold must be >= 1");
        }
        if (builder.circuitResetAfterMs < 1) {
            throw new IllegalArgumentException("circuitResetAfterMs must be >= 1");
        }
        candidates = List.copyOf(builder.candidates);
        requiredCapabilities = Set.copyOf(builder.requiredCapabilities);
        maxEstimatedCostUsd = builder.maxEstimatedCostUsd;
        seed = builder.seed;
        maxAttemptsPerRoute = builder.maxAttemptsPerRoute;
        circuitFailureThreshold = builder.circuitFailureThreshold;
        circuitResetAfterMs = builder.circuitResetAfterMs;
    }

    public static Builder builder() {
        return new Builder();
    }

    @Override
    public String name() {
        return "policy_router";
    }

    @Override
    public CompletableFuture<GavioResponse> around(
            GavioRequest request, InterceptorContext ctx, Executor callNext) {
        ctx.markFired(name());
        if ("embedding".equals(request.metadata().get("call_type"))) {
            return callNext.execute(request);
        }

        Set<String> required = new HashSet<>(requiredCapabilities);
        if (request.hasTools()) required.add("tools");
        List<RouteCandidate> eligible = new ArrayList<>();
        List<Map<String, String>> excluded = new ArrayList<>();
        for (RouteCandidate candidate : candidates) {
            List<String> missing = required.stream()
                    .filter(capability -> !candidate.capabilities().contains(capability))
                    .sorted()
                    .toList();
            if (!missing.isEmpty()) {
                excluded.add(exclusion(candidate.routeId(), "missing_capability:" + String.join(",", missing)));
                continue;
            }
            List<io.gavio.types.EndpointRegion> regions = candidate.adapter()
                    .requestEndpointRegions(request)
                    .orElseGet(candidate.adapter()::endpointRegions);
            ResidencyPolicy.Decision residency = ResidencyPolicy.evaluate(request.residency(), regions);
            if (residency != null && !residency.allowed()) {
                excluded.add(exclusion(candidate.routeId(), "residency"));
                continue;
            }
            if (maxEstimatedCostUsd != null) {
                if (candidate.estimatedCostUsd() == null) {
                    excluded.add(exclusion(candidate.routeId(), "estimated_cost_unknown"));
                    continue;
                }
                if (candidate.estimatedCostUsd() > maxEstimatedCostUsd) {
                    excluded.add(exclusion(candidate.routeId(), "estimated_cost_over_limit"));
                    continue;
                }
            }
            if (circuitIsOpen(candidate.routeId())) {
                excluded.add(exclusion(candidate.routeId(), "circuit_open"));
                continue;
            }
            eligible.add(candidate);
        }
        if (eligible.isEmpty()) {
            Map<String, Object> decision = new LinkedHashMap<>();
            decision.put("status", "no_eligible_route");
            decision.put("excludedRoutes", excluded);
            ctx.inspect("routing", decision);
            throw new ConfigurationException(
                    "PolicyRouter has no route satisfying capability, residency, budget, and circuit constraints");
        }

        Object configuredKey = request.metadata().get("routingKey");
        String requestKey = configuredKey instanceof String value && !value.isBlank()
                ? value.trim()
                : request.traceId();
        WeightedSelection weighted = weightedSelection(seed, requestKey, eligible);
        List<RouteCandidate> sorted = eligible.stream()
                .sorted((left, right) -> compareRouteIds(left.routeId(), right.routeId())).toList();
        long totalWeight = sorted.stream().mapToLong(RouteCandidate::weight).sum();
        long hash = weighted.hash();
        long bucket = weighted.bucket();
        RouteCandidate primary = sorted.stream()
                .filter(candidate -> candidate.routeId().equals(weighted.routeId()))
                .findFirst()
                .orElseThrow();
        List<RouteCandidate> fallbackOrder = new ArrayList<>();
        fallbackOrder.add(primary);
        eligible.stream()
                .filter(candidate -> !candidate.routeId().equals(primary.routeId()))
                .sorted(Comparator.comparingInt(RouteCandidate::priority)
                        .thenComparing((left, right) -> compareRouteIds(left.routeId(), right.routeId())))
                .forEach(fallbackOrder::add);

        Map<String, Object> decision = new LinkedHashMap<>();
        decision.put("status", "selected");
        decision.put("algorithm", "fnv1a32-weighted-v1");
        decision.put("selectedRoute", primary.routeId());
        decision.put("selectedProvider", primary.adapter().providerName());
        decision.put("selectedModel", primary.model());
        decision.put("selectionReason", "weighted_hash_bucket");
        decision.put("requestKeyHash", String.format("%08x", hash));
        decision.put("bucket", bucket);
        decision.put("totalWeight", totalWeight);
        decision.put("eligibleRoutes", sorted.stream().map(RouteCandidate::routeId).toList());
        decision.put("excludedRoutes", excluded);
        decision.put("fallbackOrder", fallbackOrder.stream().map(RouteCandidate::routeId).toList());
        List<Map<String, Object>> attempts = new ArrayList<>();
        decision.put("attempts", attempts);
        ctx.state().put(ROUTING_DECISION_KEY, decision);
        ctx.inspect("routing", decision);

        Throwable lastError = null;
        for (int candidateIndex = 0; candidateIndex < fallbackOrder.size(); candidateIndex++) {
            RouteCandidate candidate = fallbackOrder.get(candidateIndex);
            for (int attempt = 1; attempt <= maxAttemptsPerRoute; attempt++) {
                GavioRequest rerouted = request.withProvider(Provider.coerce(candidate.adapter().providerName()))
                        .withModel(candidate.model());
                ctx.state().put(ACTIVE_ADAPTER_KEY, candidate.adapter());
                ctx.state().put("gavio:routing-route", candidate.routeId());
                Map<String, Object> attemptRecord = new LinkedHashMap<>();
                attemptRecord.put("routeId", candidate.routeId());
                attemptRecord.put("attempt", attempt);
                attempts.add(attemptRecord);
                try {
                    GavioResponse response = callNext.execute(rerouted).join();
                    recordSuccess(candidate.routeId());
                    return CompletableFuture.completedFuture(response);
                } catch (Throwable wrapper) {
                    Throwable error = unwrap(wrapper);
                    if (!isRetryable(error)) throw asRuntime(error);
                    lastError = error;
                    recordFailure(candidate.routeId());
                    boolean retryingSameRoute = attempt < maxAttemptsPerRoute && !circuitIsOpen(candidate.routeId());
                    boolean retryingFallback = !retryingSameRoute
                            && fallbackOrder.subList(candidateIndex + 1, fallbackOrder.size()).stream()
                                    .anyMatch(next -> !circuitIsOpen(next.routeId()));
                    boolean retrying = retryingSameRoute || retryingFallback;
                    ctx.recordRetryCause(retryCause(candidate.routeId(), attempt, error, retrying));
                    if (retrying) ctx.incrementRetryCount();
                    if (!retryingSameRoute) break;
                }
            }
        }
        throw asRuntime(lastError);
    }

    public static long fnv1a32(String value) {
        int hash = 0x811c9dc5;
        for (byte valueByte : value.getBytes(StandardCharsets.UTF_8)) {
            hash ^= Byte.toUnsignedInt(valueByte);
            hash *= 0x01000193;
        }
        return Integer.toUnsignedLong(hash);
    }

    /** Cross-SDK weighted selection result for a stable request key. */
    public static WeightedSelection weightedSelection(
            String seed, String requestKey, List<RouteCandidate> candidates) {
        List<RouteCandidate> sorted = candidates.stream()
                .sorted((left, right) -> compareRouteIds(left.routeId(), right.routeId())).toList();
        long totalWeight = sorted.stream().mapToLong(RouteCandidate::weight).sum();
        if (sorted.isEmpty() || totalWeight < 1) {
            throw new IllegalArgumentException("weighted route selection requires at least one candidate");
        }
        long hash = fnv1a32(seed + "\0" + requestKey);
        long bucket = Long.remainderUnsigned(hash, totalWeight);
        return new WeightedSelection(hash, bucket, selectByBucket(sorted, bucket).routeId());
    }

    public record WeightedSelection(long hash, long bucket, String routeId) {}

    private static int compareRouteIds(String left, String right) {
        byte[] leftBytes = left.getBytes(StandardCharsets.UTF_8);
        byte[] rightBytes = right.getBytes(StandardCharsets.UTF_8);
        int sharedLength = Math.min(leftBytes.length, rightBytes.length);
        for (int index = 0; index < sharedLength; index++) {
            int comparison = Integer.compare(Byte.toUnsignedInt(leftBytes[index]), Byte.toUnsignedInt(rightBytes[index]));
            if (comparison != 0) return comparison;
        }
        return Integer.compare(leftBytes.length, rightBytes.length);
    }

    private synchronized boolean circuitIsOpen(String routeId) {
        Circuit circuit = circuits.get(routeId);
        if (circuit == null || circuit.openedAtMs == null) return false;
        if (System.nanoTime() / 1_000_000L - circuit.openedAtMs >= circuitResetAfterMs) {
            circuit.failures = 0;
            circuit.openedAtMs = null;
            return false;
        }
        return true;
    }

    private synchronized void recordFailure(String routeId) {
        Circuit circuit = circuits.computeIfAbsent(routeId, ignored -> new Circuit());
        circuit.failures++;
        if (circuit.failures >= circuitFailureThreshold) {
            circuit.openedAtMs = System.nanoTime() / 1_000_000L;
        }
    }

    private synchronized void recordSuccess(String routeId) {
        circuits.put(routeId, new Circuit());
    }

    private static RouteCandidate selectByBucket(List<RouteCandidate> candidates, long bucket) {
        long offset = 0;
        for (RouteCandidate candidate : candidates) {
            offset += candidate.weight();
            if (bucket < offset) return candidate;
        }
        throw new IllegalStateException("weighted route bucket fell outside the candidate weights");
    }

    private static Map<String, String> exclusion(String routeId, String reason) {
        return Map.of("routeId", routeId, "reason", reason);
    }

    private static boolean isRetryable(Throwable error) {
        if (error instanceof TimeoutException || error instanceof RateLimitException
                || error instanceof ServerException || error instanceof ProviderUnavailableException) {
            return true;
        }
        if (!(error instanceof ProviderException providerError)) return false;
        Integer status = providerError.statusCode();
        return status != null && (status == 429 || status >= 500 && status <= 599);
    }

    private static Map<String, Object> retryCause(
            String routeId, int attempt, Throwable error, boolean retrying) {
        Map<String, Object> cause = new LinkedHashMap<>();
        cause.put("attempt", attempt);
        cause.put("errorType", error.getClass().getSimpleName());
        cause.put("retrying", retrying);
        cause.put("routeId", routeId);
        if (error instanceof ProviderException providerError) {
            if (providerError.statusCode() != null) cause.put("statusCode", providerError.statusCode());
            if (providerError.providerRequestId() != null) cause.put("providerRequestId", providerError.providerRequestId());
        }
        return cause;
    }

    private static Throwable unwrap(Throwable error) {
        while (error instanceof CompletionException && error.getCause() != null) error = error.getCause();
        return error;
    }

    private static RuntimeException asRuntime(Throwable error) {
        return error instanceof RuntimeException runtime ? runtime : new CompletionException(error);
    }

    private static final class Circuit {
        private int failures;
        private Long openedAtMs;
    }

    /** Builder for {@link PolicyRouter}. */
    public static final class Builder {
        private final List<RouteCandidate> candidates = new ArrayList<>();
        private final Set<String> requiredCapabilities = new HashSet<>();
        private Double maxEstimatedCostUsd;
        private String seed = "gavio-route-v1";
        private int maxAttemptsPerRoute = 1;
        private int circuitFailureThreshold = 3;
        private long circuitResetAfterMs = 30_000;

        public Builder candidate(RouteCandidate candidate) {
            candidates.add(candidate);
            return this;
        }

        public Builder candidate(ProviderAdapter adapter, String model) {
            return candidate(new RouteCandidate(adapter.providerName(), adapter, model));
        }

        public Builder requiredCapability(String capability) {
            requiredCapabilities.add(capability);
            return this;
        }

        public Builder maxEstimatedCostUsd(Double value) {
            maxEstimatedCostUsd = value;
            return this;
        }

        public Builder seed(String value) {
            seed = value;
            return this;
        }

        public Builder maxAttemptsPerRoute(int value) {
            maxAttemptsPerRoute = value;
            return this;
        }

        public Builder circuitFailureThreshold(int value) {
            circuitFailureThreshold = value;
            return this;
        }

        public Builder circuitResetAfterMs(long value) {
            circuitResetAfterMs = value;
            return this;
        }

        public PolicyRouter build() {
            return new PolicyRouter(this);
        }
    }
}
