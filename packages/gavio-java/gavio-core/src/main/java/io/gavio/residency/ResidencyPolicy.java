package io.gavio.residency;

import io.gavio.GavioException.ResidencyPolicyBlockedException;
import io.gavio.GavioRequest;
import io.gavio.interceptors.InterceptorContext;
import io.gavio.types.EndpointRegion;
import io.gavio.types.ResidencyRequirement;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Shared F-RES-01 matching, event recording, and fail-closed enforcement. */
public final class ResidencyPolicy {

    private ResidencyPolicy() {
    }

    public static Decision evaluate(ResidencyRequirement requested, List<EndpointRegion> endpointRegions) {
        if (requested == null) {
            return null;
        }
        List<EndpointRegion> endpoints = endpointRegions == null ? List.of()
                : endpointRegions.stream().sorted(Comparator.comparing(EndpointRegion::id)).toList();
        boolean allowed = !endpoints.isEmpty() && endpoints.stream().allMatch(requested::matches);
        return new Decision(requested, endpoints, allowed);
    }

    public static void record(InterceptorContext ctx, Decision decision) {
        String outcome = decision.allowed() ? "allow" : ctx.dryRun() ? "would_block" : "deny";
        Map<String, Object> event = new LinkedHashMap<>();
        event.put("requestedResidency", decision.requested().toWire());
        event.put("endpointRegions", decision.endpointRegions().stream().map(EndpointRegion::toMap).toList());
        event.put("outcome", outcome);
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> events = (List<Map<String, Object>>) ctx.state()
                .computeIfAbsent("data_residency_events", ignored -> new ArrayList<Map<String, Object>>());
        events.add(event);
        ctx.inspect("data_residency", event);
        if (!decision.allowed()) {
            ctx.state().put("data_residency_blocked", true);
        }
    }

    public static void enforce(GavioRequest request, List<EndpointRegion> endpointRegions,
            InterceptorContext ctx) {
        Decision decision = evaluate(request.residency(), endpointRegions);
        if (decision == null) {
            return;
        }
        record(ctx, decision);
        if (!decision.allowed()) {
            throw new ResidencyPolicyBlockedException(
                    decision.requested().toWire(),
                    decision.endpointRegions().stream().map(EndpointRegion::toMap).toList(),
                    ctx.dryRun() ? "dry_run_would_block" : "endpoint_region_not_allowed");
        }
    }

    public record Decision(
            ResidencyRequirement requested,
            List<EndpointRegion> endpointRegions,
            boolean allowed) {
        public Decision {
            endpointRegions = List.copyOf(endpointRegions);
        }
    }
}
