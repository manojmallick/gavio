package io.gavio.inspector;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/** Attempt-level modeled-cost reconciliation over a bounded Inspector event set. */
public final class CostReconciliationReport {

    private CostReconciliationReport() {}

    public static Map<String, Object> build(List<Map<String, Object>> events, String taskId) {
        Map<String, String> traceTasks = new HashMap<>();
        Set<String> taskTraces = new HashSet<>();
        Map<String, Map<String, Object>> seenEvents = new HashMap<>();
        Set<String> conflictingEventIds = new HashSet<>();
        Map<String, Map<String, Object>> attempts = new HashMap<>();
        Set<String> denied = new HashSet<>();
        Set<String> cacheHits = new HashSet<>();

        for (Map<String, Object> event : events) {
            String traceId = string(event.get("traceId"));
            String type = string(event.get("type"));
            Map<String, Object> data = objectMap(event.get("data"));
            if (traceId == null || type == null) continue;
            String eventId = string(event.get("eventId"));
            if (eventId == null) eventId = traceId + ":" + String.valueOf(event.get("seq")) + ":" + type;
            Map<String, Object> previousEvent = seenEvents.get(eventId);
            if (previousEvent != null) {
                if (!previousEvent.equals(event)
                        && isProviderAttemptEvent(previousEvent.get("type"))
                        && isProviderAttemptEvent(type)) {
                    markConflictingDelivery(attempts, previousEvent);
                    markConflictingDelivery(attempts, event);
                    conflictingEventIds.add(eventId);
                }
                continue;
            }
            seenEvents.put(eventId, event);
            if ("trace.start".equals(type)) {
                String assignedTask = value(data.get("rootRunId"), traceId);
                traceTasks.put(traceId, assignedTask);
                if (taskId.equals(assignedTask)) taskTraces.add(traceId);
                continue;
            }
            String assignedTask = value(data.get("rootRunId"), traceTasks.getOrDefault(traceId, traceId));
            if (!taskId.equals(assignedTask)) continue;
            taskTraces.add(traceId);

            if ("provider.call.start".equals(type)) {
                String attemptId = value(data.get("attemptId"), traceId + ":" + value(data.get("attempt"), "1"));
                Map<String, Object> item = attempts.computeIfAbsent(attemptKey(traceId, attemptId),
                        id -> newAttempt(attemptId, traceId));
                item.put("provider", data.getOrDefault("provider", item.get("provider")));
                item.put("model", data.getOrDefault("model", item.get("model")));
                item.put("attempt", data.getOrDefault("attempt", item.get("attempt")));
            } else if ("provider.call.end".equals(type)) {
                String attemptId = value(data.get("attemptId"), traceId + ":" + value(data.get("attempt"), "1"));
                Map<String, Object> item = attempts.computeIfAbsent(attemptKey(traceId, attemptId),
                        id -> newAttempt(attemptId, traceId));
                Map<String, Object> assessment = objectMap(data.get("gavioCostAssessment"));
                Map<String, Object> state = assessmentState(assessment);
                item.put("providerStatus", data.get("status"));
                if (assessment != null) {
                    item.put("model", assessment.getOrDefault("model", item.get("model")));
                    item.put("rateCardId", assessment.get("rateCardId"));
                    for (String evidenceKey : List.of("rateCardDigest", "requestedModel", "resolutionSource",
                            "valuationTime", "effectiveFrom", "effectiveTo", "usage", "rateComponents")) {
                        if (assessment.containsKey(evidenceKey)) item.put(evidenceKey, assessment.get(evidenceKey));
                    }
                    item.put("source", assessment.get("source"));
                    item.put("verification", assessment.get("verification"));
                }
                applyAssessment(item, state);
            } else if ("trace.end".equals(type)) {
                if ("blocked".equals(data.get("status"))) denied.add(traceId);
                if (Boolean.TRUE.equals(data.get("cacheHit"))) cacheHits.add(traceId);
            }
        }

        Map<String, BigDecimal> totals = new HashMap<>();
        Map<String, Integer> retryCounts = new HashMap<>();
        int unknown = 0;
        int conflicts = 0;
        for (Map<String, Object> item : attempts.values()) {
            String traceId = String.valueOf(item.get("traceId"));
            retryCounts.merge(traceId, 1, Integer::sum);
            String status = String.valueOf(item.get("status"));
            if ("priced".equals(status) || "free".equals(status)) {
                String currency = value(item.get("currency"), "USD");
                BigDecimal amount = new BigDecimal(String.valueOf(item.get("amount")));
                totals.merge(currency, amount, BigDecimal::add);
            } else if ("conflict".equals(status)) conflicts++;
            else unknown++;
        }
        Map<String, String> byCurrency = new java.util.TreeMap<>();
        totals.forEach((currency, amount) -> byCurrency.put(currency,
                amount.setScale(12, RoundingMode.HALF_EVEN).toPlainString()));
        int retries = retryCounts.values().stream().mapToInt(count -> Math.max(0, count - 1)).sum();
        boolean partial = unknown > 0 || conflicts > 0;
        Set<String> attemptedTraces = new HashSet<>();
        attempts.values().forEach(item -> attemptedTraces.add(String.valueOf(item.get("traceId"))));
        List<Map<String, Object>> orderedAttempts = new ArrayList<>(attempts.values());
        orderedAttempts.sort(Comparator.comparing((Map<String, Object> item) -> String.valueOf(item.get("attemptId")))
                .thenComparing(item -> String.valueOf(item.get("traceId"))));

        Map<String, Object> report = new LinkedHashMap<>();
        report.put("schemaVersion", "gavio.cost-reconciliation.v1");
        report.put("evidenceScope", "supplied-event-window");
        report.put("taskId", taskId);
        report.put("coverage", partial ? "partial" : "complete");
        report.put("requestCount", taskTraces.size());
        report.put("providerAttempts", attempts.size());
        report.put("retries", retries);
        report.put("deniedBeforeDispatch", denied.stream().filter(traceId -> !attemptedTraces.contains(traceId)).count());
        report.put("localCacheHits", cacheHits.size());
        report.put("knownModeledSubtotalByCurrency", byCurrency);
        report.put("knownModeledSubtotalUsd", byCurrency.get("USD"));
        report.put("unknownDispatchedAttempts", unknown);
        report.put("conflictingAttempts", conflicts);
        report.put("independentBillStatus", "unavailable");
        report.put("taskCorrectness", "ungraded");
        report.put("attempts", orderedAttempts);
        report.put("nextAction", partial
                ? "Resolve every unknown or conflicting dispatched attempt before treating the modeled subtotal as complete."
                : "Modeled usage is covered. An independent provider bill is still unavailable.");
        return report;
    }

    private static void markConflictingDelivery(Map<String, Map<String, Object>> attempts,
            Map<String, Object> event) {
        String traceId = string(event.get("traceId"));
        if (traceId == null) return;
        Map<String, Object> data = objectMap(event.get("data"));
        String attemptId = value(data.get("attemptId"),
                traceId + ":" + value(data.get("attempt"), "1"));
        Map<String, Object> item = attempts.get(attemptKey(traceId, attemptId));
        if (item == null) return;
        item.put("status", "conflict");
        item.put("amount", null);
        item.put("reason", "conflicting-event-id-payload");
    }

    private static boolean isProviderAttemptEvent(Object type) {
        return "provider.call.start".equals(type) || "provider.call.end".equals(type);
    }

    private static String attemptKey(String traceId, String attemptId) {
        return traceId + "\u0000" + attemptId;
    }

    private static Map<String, Object> newAttempt(String attemptId, String traceId) {
        Map<String, Object> item = new LinkedHashMap<>();
        item.put("attemptId", attemptId);
        item.put("traceId", traceId);
        item.put("status", "pending");
        item.put("amount", null);
        item.put("currency", null);
        item.put("reason", "attempt-dispatched-awaiting-usage");
        return item;
    }

    private static Map<String, Object> assessmentState(Map<String, Object> value) {
        if (value == null) return state("unknown", null, null, "usage-assessment-missing");
        String status = string(value.get("status"));
        String amount = string(value.get("amount"));
        String currency = string(value.get("currency"));
        if (("priced".equals(status) || "free".equals(status)) && amount != null && currency != null
                && amount.matches("(?:0|[1-9]\\d*)\\.\\d{12}")) {
            try {
                BigDecimal parsed = new BigDecimal(amount);
                if (parsed.signum() >= 0) return state(status, parsed.toPlainString(), currency, value.get("reason"));
            } catch (NumberFormatException ignored) {
                // Invalid assessment amounts are surfaced as a conflict below.
            }
            return state("conflict", null, currency, "invalid-assessment-amount");
        }
        if ("priced".equals(status) || "free".equals(status)) {
            return state("conflict", null, currency, "invalid-assessment-amount");
        }
        if ("invalid".equals(status)) return state("unknown", null, currency, value.getOrDefault("reason", "invalid-assessment"));
        return state("unknown", null, currency, value.getOrDefault("reason", "usage-unavailable"));
    }

    private static Map<String, Object> state(String status, String amount, String currency, Object reason) {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("status", status);
        out.put("amount", amount);
        out.put("currency", currency);
        if (reason != null) out.put("reason", reason);
        return out;
    }

    private static void applyAssessment(Map<String, Object> item, Map<String, Object> next) {
        String oldStatus = String.valueOf(item.get("status"));
        String newStatus = String.valueOf(next.get("status"));
        if (("priced".equals(oldStatus) || "free".equals(oldStatus))
                && ("priced".equals(newStatus) || "free".equals(newStatus))) {
            if (!java.util.Objects.equals(item.get("amount"), next.get("amount"))
                    || !java.util.Objects.equals(item.get("currency"), next.get("currency"))) {
                item.put("status", "conflict");
                item.put("reason", "conflicting-attempt-assessments");
            }
            return;
        }
        if ("conflict".equals(oldStatus)) return;
        if ("priced".equals(newStatus) || "free".equals(newStatus)
                || (!"priced".equals(oldStatus) && !"free".equals(oldStatus))) {
            item.putAll(next);
            if (("priced".equals(newStatus) || "free".equals(newStatus)) && !next.containsKey("reason")) {
                item.put("reason", null);
            }
        }
    }

    private static Map<String, Object> objectMap(Object value) {
        if (!(value instanceof Map<?, ?> map)) return null;
        Map<String, Object> out = new LinkedHashMap<>();
        map.forEach((key, item) -> out.put(String.valueOf(key), item));
        return out;
    }

    private static String string(Object value) {
        return value instanceof String text ? text : null;
    }

    private static String value(Object candidate, String fallback) {
        return candidate == null ? fallback : String.valueOf(candidate);
    }
}
