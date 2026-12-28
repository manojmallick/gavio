package io.gavio.interceptors.reliability;

import io.gavio.providers.ProviderAdapter;
import java.util.Set;

/** A provider adapter and model that can be selected by {@link PolicyRouter}. */
public record RouteCandidate(
        String routeId,
        ProviderAdapter adapter,
        String model,
        Set<String> capabilities,
        int weight,
        int priority,
        Double estimatedCostUsd) {

    public RouteCandidate(String routeId, ProviderAdapter adapter, String model) {
        this(routeId, adapter, model, Set.of(), 1, 100, null);
    }

    public RouteCandidate(String routeId, ProviderAdapter adapter, String model, Set<String> capabilities) {
        this(routeId, adapter, model, capabilities, 1, 100, null);
    }

    public RouteCandidate(
            String routeId, ProviderAdapter adapter, String model, Set<String> capabilities, int weight) {
        this(routeId, adapter, model, capabilities, weight, 100, null);
    }

    public RouteCandidate {
        if (routeId == null || routeId.isBlank()) {
            throw new IllegalArgumentException("routeId must be a non-empty string");
        }
        if (adapter == null) {
            throw new IllegalArgumentException("route adapter must not be null");
        }
        if (model == null || model.isBlank()) {
            throw new IllegalArgumentException("route model must be a non-empty string");
        }
        if (weight < 1) {
            throw new IllegalArgumentException("route weight must be a positive integer");
        }
        if (estimatedCostUsd != null && (!Double.isFinite(estimatedCostUsd) || estimatedCostUsd < 0)) {
            throw new IllegalArgumentException("estimatedCostUsd must be a finite non-negative number");
        }
        capabilities = capabilities == null ? Set.of() : Set.copyOf(capabilities);
    }
}
