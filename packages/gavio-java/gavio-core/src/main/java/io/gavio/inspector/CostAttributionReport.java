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

/** Dimension-grouped modeled cost over a supplied runtime-event window. */
public final class CostAttributionReport {

    private static final Map<String, String> GROUP_FIELDS = Map.ofEntries(
            Map.entry("provider", "provider"),
            Map.entry("model", "model"),
            Map.entry("agent_id", "agentId"),
            Map.entry("session_id", "sessionId"),
            Map.entry("feature", "feature"),
            Map.entry("tenant", "tenant"),
            Map.entry("user", "user"),
            Map.entry("endpoint", "endpoint"),
            Map.entry("environment", "environment"),
            Map.entry("workflow", "workflow"),
            Map.entry("tool", "tool"),
            Map.entry("middleware_chain", "middlewareChain"));
    private static final Set<String> COST_DIMENSIONS = Set.of(
            "feature", "tenant", "user", "endpoint", "environment", "workflow", "tool");
    private static final Set<String> ATTEMPT_GROUPS = Set.of("provider", "model");

    private CostAttributionReport() {}

    public static Map<String, Object> build(List<Map<String, Object>> events, String groupBy) {
        if (!GROUP_FIELDS.containsKey(groupBy)) {
            throw new IllegalArgumentException("groupBy must be one of " + GROUP_FIELDS.keySet().stream().sorted().toList());
        }
        Map<String, TraceInfo> traceInfo = new HashMap<>();
        Map<String, Map<String, Object>> seenEvents = new HashMap<>();
        Set<String> conflictingEventIds = new HashSet<>();
        Set<String> conflictingAttemptKeys = new HashSet<>();
        int replayedEventDeliveries = 0;
        int malformedDimensionValues = 0;

        for (int index = 0; index < events.size(); index++) {
            Map<String, Object> event = events.get(index);
            if (event == null) throw new IllegalArgumentException("runtime event " + (index + 1) + " must be an object");
            String eventId = nonEmptyString(event.get("eventId"));
            String traceId = nonEmptyString(event.get("traceId"));
            String type = nonEmptyString(event.get("type"));
            Map<String, Object> data = objectMap(event.get("data"));
            if (eventId == null) throw new IllegalArgumentException("runtime event " + (index + 1) + " is missing a stable eventId");
            if (traceId == null) throw new IllegalArgumentException("runtime event " + (index + 1) + " has no traceId");
            if (!"1.0".equals(event.get("schemaVersion")) || type == null || data == null) {
                throw new IllegalArgumentException("runtime event " + (index + 1) + " has a malformed envelope");
            }

            TraceInfo info = traceInfo.computeIfAbsent(traceId, TraceInfo::new);
            String assignedTask = nonEmptyString(data.get("rootRunId"));
            if (!info.hasStart && assignedTask != null) info.taskId = assignedTask;

            Map<String, Object> prior = seenEvents.get(eventId);
            if (prior != null) {
                if (prior.equals(event)) {
                    replayedEventDeliveries++;
                } else {
                    conflictingEventIds.add(eventId);
                    for (Map<String, Object> conflicted : List.of(prior, event)) {
                        String ownerTraceId = nonEmptyString(conflicted.get("traceId"));
                        TraceInfo owner = ownerTraceId == null ? null : traceInfo.get(ownerTraceId);
                        String ownerType = nonEmptyString(conflicted.get("type"));
                        Map<String, Object> ownerData = objectMap(conflicted.get("data"));
                        if (owner == null || ownerData.isEmpty()) continue;
                        if ("trace.start".equals(ownerType)) owner.dimensionConflict = true;
                        if ("trace.end".equals(ownerType)) {
                            owner.endConflict = true;
                            owner.endStatus = null;
                            owner.cacheHit = false;
                            if ("middleware_chain".equals(groupBy)) owner.dimensionConflict = true;
                        }
                        if ("provider.call.start".equals(ownerType) || "provider.call.end".equals(ownerType)) {
                            conflictingAttemptKeys.add(attemptKey(ownerTraceId, attemptId(ownerTraceId, ownerData)));
                        }
                    }
                }
                continue;
            }
            seenEvents.put(eventId, event);

            if ("trace.start".equals(type)) {
                String taskId = nonEmptyString(data.get("rootRunId"));
                if (taskId == null) taskId = traceId;
                DimensionValue picked = groupValue(data, groupBy);
                if (picked.malformed() && !"middleware_chain".equals(groupBy)) malformedDimensionValues++;
                if (!info.hasStart) {
                    info.taskId = taskId;
                    info.hasStart = true;
                    if (!"middleware_chain".equals(groupBy)) {
                        info.groupValue = picked.value();
                        info.hasGroupValue = true;
                    }
                } else if (!info.taskId.equals(taskId) || (!"middleware_chain".equals(groupBy)
                        && !java.util.Objects.equals(info.groupValue, picked.value()))) {
                    info.dimensionConflict = true;
                }
            } else if ("trace.end".equals(type)) {
                if ("middleware_chain".equals(groupBy)) {
                    DimensionValue picked = groupValue(data, groupBy);
                    if (picked.malformed()) malformedDimensionValues++;
                    if (!info.hasGroupValue) {
                        info.groupValue = picked.value();
                        info.hasGroupValue = true;
                    } else if (!java.util.Objects.equals(info.groupValue, picked.value())) {
                        info.dimensionConflict = true;
                    }
                }
                boolean cacheHit = Boolean.TRUE.equals(data.get("cacheHit"));
                if (!info.endSeen) {
                    info.endStatus = data.get("status");
                    info.cacheHit = cacheHit;
                    info.endSeen = true;
                } else if (!java.util.Objects.equals(info.endStatus, data.get("status")) || info.cacheHit != cacheHit) {
                    info.endConflict = true;
                    info.endStatus = null;
                    info.cacheHit = false;
                }
            }
        }

        Set<String> taskIds = new HashSet<>();
        traceInfo.values().forEach(info -> taskIds.add(info.taskId));
        Map<String, Map<String, Object>> attemptsById = new HashMap<>();
        taskIds.stream().sorted().forEach(taskId -> {
            Map<String, Object> report = CostReconciliationReport.build(events, taskId);
            for (Map<String, Object> attempt : maps(report.get("attempts"))) {
                String attemptId = nonEmptyString(attempt.get("attemptId"));
                String traceId = nonEmptyString(attempt.get("traceId"));
                if (attemptId != null && traceId != null) attemptsById.put(attemptKey(traceId, attemptId), attempt);
            }
        });
        int attemptsWithGroupValue = 0;
        int attemptsWithoutGroupValue = 0;
        for (Map.Entry<String, Map<String, Object>> entry : attemptsById.entrySet()) {
            Map<String, Object> attempt = entry.getValue();
            String traceId = nonEmptyString(attempt.get("traceId"));
            TraceInfo info = traceId == null ? null : traceInfo.get(traceId);
            String groupValue;
            if (ATTEMPT_GROUPS.contains(groupBy)) {
                Object rawValue = attempt.get(groupBy);
                if (rawValue == null) groupValue = null;
                else if (rawValue instanceof String text) {
                    groupValue = text.trim().isEmpty() ? null : text.trim();
                    if (groupValue == null) malformedDimensionValues++;
                } else {
                    groupValue = null;
                    malformedDimensionValues++;
                }
            } else {
                groupValue = info == null ? null : info.groupValue;
            }
            if (info != null && info.dimensionConflict) groupValue = null;
            attempt.put("groupValue", groupValue);
            if (conflictingAttemptKeys.contains(entry.getKey())) {
                attempt.put("status", "conflict");
                attempt.put("amount", null);
                attempt.put("reason", "conflicting-event-id-payload");
            }
            if (groupValue == null) attemptsWithoutGroupValue++;
            else attemptsWithGroupValue++;
        }
        Map<String, List<Map<String, Object>>> attemptsByTrace = new HashMap<>();
        attemptsById.values().forEach(attempt -> {
            String traceId = nonEmptyString(attempt.get("traceId"));
            if (traceId != null) attemptsByTrace.computeIfAbsent(traceId, ignored -> new ArrayList<>()).add(attempt);
        });

        Map<String, GroupTotals> groups = new HashMap<>();
        Map<String, BigDecimal> totalByCurrency = new HashMap<>();
        Map<String, BigDecimal> attributedByCurrency = new HashMap<>();
        int unknownAttempts = 0;
        int conflictingAttempts = 0;
        int deniedBeforeDispatch = 0;
        int localCacheHits = 0;
        int providerAttempts = 0;
        int retries = 0;
        int requestsWithGroupValue = 0;
        int conflictingDimensionAssignments = 0;

        for (Map.Entry<String, TraceInfo> entry : traceInfo.entrySet()) {
            String traceId = entry.getKey();
            TraceInfo info = entry.getValue();
            List<Map<String, Object>> traceAttempts = attemptsByTrace.getOrDefault(traceId, List.of());
            Set<String> requestValues = new HashSet<>();
            if (ATTEMPT_GROUPS.contains(groupBy) && !traceAttempts.isEmpty()) {
                for (Map<String, Object> attempt : traceAttempts) {
                    requestValues.add((String) attempt.get("groupValue"));
                }
            } else {
                requestValues.add(info.dimensionConflict ? null : info.groupValue);
            }
            boolean hasAssignedValue = requestValues.stream().anyMatch(value -> value != null);
            if (hasAssignedValue) requestsWithGroupValue++;
            if (info.dimensionConflict) conflictingDimensionAssignments++;
            for (String value : requestValues) groups.computeIfAbsent(value, GroupTotals::new).requests++;
            providerAttempts += traceAttempts.size();
            retries += Math.max(0, traceAttempts.size() - 1);
            String noAttemptValue = info.dimensionConflict ? null : info.groupValue;

            if ("blocked".equals(info.endStatus) && traceAttempts.isEmpty() && !info.endConflict) {
                groups.computeIfAbsent(noAttemptValue, GroupTotals::new).deniedBeforeDispatch++;
                deniedBeforeDispatch++;
            }
            if (info.cacheHit && !info.endConflict) {
                groups.computeIfAbsent(noAttemptValue, GroupTotals::new).localCacheHits++;
                localCacheHits++;
            }

            for (Map<String, Object> attempt : traceAttempts) {
                String value = (String) attempt.get("groupValue");
                GroupTotals group = groups.computeIfAbsent(value, GroupTotals::new);
                group.providerAttempts++;
                if (ATTEMPT_GROUPS.contains(groupBy)) {
                    try {
                        if (Integer.parseInt(String.valueOf(attempt.getOrDefault("attempt", 1))) > 1) group.retries++;
                    } catch (NumberFormatException ignored) {
                        // Missing or malformed attempt ordinal is not inferred as a retry.
                    }
                }
                String status = String.valueOf(attempt.get("status"));
                if ("priced".equals(status) || "free".equals(status)) {
                    String currency = value(attempt.get("currency"), "USD");
                    BigDecimal amount = new BigDecimal(String.valueOf(attempt.get("amount")));
                    totalByCurrency.merge(currency, amount, BigDecimal::add);
                    group.known.merge(currency, amount, BigDecimal::add);
                    if (value != null) attributedByCurrency.merge(currency, amount, BigDecimal::add);
                } else if ("conflict".equals(status)) {
                    group.conflictingAttempts++;
                    conflictingAttempts++;
                } else {
                    group.unknownDispatchedAttempts++;
                    unknownAttempts++;
                }
            }
            if (!ATTEMPT_GROUPS.contains(groupBy) && traceAttempts.size() > 1) {
                groups.computeIfAbsent(noAttemptValue, GroupTotals::new).retries += traceAttempts.size() - 1;
            }
        }

        int requestsWithoutGroupValue = traceInfo.size() - requestsWithGroupValue;
        boolean partial = requestsWithoutGroupValue > 0 || attemptsWithoutGroupValue > 0 || malformedDimensionValues > 0
                || conflictingDimensionAssignments > 0 || !conflictingEventIds.isEmpty()
                || unknownAttempts > 0 || conflictingAttempts > 0;
        List<GroupTotals> orderedGroups = new ArrayList<>(groups.values());
        orderedGroups.sort(Comparator.comparing((GroupTotals group) -> group.value != null)
                .thenComparing(group -> group.value == null ? "" : group.value));
        Map<String, String> totals = formatTotals(totalByCurrency);
        GroupTotals unassigned = groups.get(null);
        String nextAction;
        if (unknownAttempts > 0 || conflictingAttempts > 0 || !conflictingEventIds.isEmpty()) {
            nextAction = "Resolve every unknown or conflicting provider attempt before treating known modeled subtotals as complete.";
        } else if (requestsWithoutGroupValue > 0 || attemptsWithoutGroupValue > 0
                || malformedDimensionValues > 0 || conflictingDimensionAssignments > 0) {
            nextAction = "Supply a valid cost dimension for each request before treating attribution as complete.";
        } else {
            nextAction = "Modeled usage and attribution are covered for the supplied event window. An independent provider bill is unavailable.";
        }

        Map<String, Object> report = new LinkedHashMap<>();
        report.put("schemaVersion", "gavio.cost-attribution.v1");
        report.put("evidenceScope", "supplied-event-window");
        report.put("inputFormat", "gavio.runtime-event.v1");
        report.put("groupBy", groupBy);
        report.put("coverage", partial ? "partial" : "complete");
        report.put("eventCount", events.size());
        report.put("uniqueEventCount", seenEvents.size());
        report.put("replayedEventDeliveries", replayedEventDeliveries);
        report.put("conflictingEventIds", conflictingEventIds.size());
        report.put("requestCount", traceInfo.size());
        report.put("requestsWithGroupValue", requestsWithGroupValue);
        report.put("requestsWithoutGroupValue", requestsWithoutGroupValue);
        report.put("attemptsWithGroupValue", attemptsWithGroupValue);
        report.put("attemptsWithoutGroupValue", attemptsWithoutGroupValue);
        report.put("malformedDimensionValues", malformedDimensionValues);
        report.put("conflictingDimensionAssignments", conflictingDimensionAssignments);
        report.put("providerAttempts", providerAttempts);
        report.put("retries", retries);
        report.put("deniedBeforeDispatch", deniedBeforeDispatch);
        report.put("localCacheHits", localCacheHits);
        report.put("knownModeledSubtotalByCurrency", totals);
        report.put("knownModeledSubtotalUsd", totals.get("USD"));
        report.put("attributedKnownSubtotalByCurrency", formatTotals(attributedByCurrency));
        report.put("unassignedKnownSubtotalByCurrency", formatTotals(unassigned == null ? Map.of() : unassigned.known));
        report.put("unknownDispatchedAttempts", unknownAttempts);
        report.put("conflictingAttempts", conflictingAttempts);
        report.put("independentBillStatus", "unavailable");
        report.put("taskCorrectness", "ungraded");
        report.put("groups", orderedGroups.stream().map(GroupTotals::toMap).toList());
        List<Map<String, Object>> orderedAttempts = new ArrayList<>(attemptsById.values());
        orderedAttempts.sort(Comparator.comparing((Map<String, Object> attempt) -> String.valueOf(attempt.get("traceId")))
                .thenComparing(attempt -> String.valueOf(attempt.get("attemptId"))));
        report.put("attempts", orderedAttempts.stream().map(attempt -> {
            String traceId = String.valueOf(attempt.get("traceId"));
            TraceInfo info = traceInfo.get(traceId);
            Map<String, Object> result = new LinkedHashMap<>();
            result.put("attemptId", attempt.get("attemptId"));
            result.put("traceId", attempt.get("traceId"));
            result.put("groupValue", attempt.get("groupValue"));
            result.put("provider", attempt.get("provider"));
            result.put("model", attempt.get("model"));
            result.put("status", attempt.get("status"));
            result.put("amount", attempt.get("amount"));
            result.put("currency", attempt.get("currency"));
            result.put("reason", attempt.get("reason"));
            return result;
        }).toList());
        report.put("nextAction", nextAction);
        return report;
    }

    private static DimensionValue groupValue(Map<String, Object> data, String groupBy) {
        Object raw;
        if (COST_DIMENSIONS.contains(groupBy)) {
            Object dimensions = data.get("costDimensions");
            if (data.containsKey("costDimensions") && !(dimensions instanceof Map<?, ?>)) {
                return new DimensionValue(null, true);
            }
            raw = objectMap(dimensions).get(groupBy);
        } else {
            raw = data.get(GROUP_FIELDS.get(groupBy));
            if ("middleware_chain".equals(groupBy)) {
                if (raw == null) raw = data.get("interceptorsFired");
                if (raw instanceof List<?> list) {
                    if (list.stream().anyMatch(item -> !(item instanceof String))) {
                        return new DimensionValue(null, true);
                    }
                    raw = list.isEmpty() ? "[]" : list.stream().map(String.class::cast)
                            .collect(java.util.stream.Collectors.joining(">"));
                }
            }
        }
        if (raw == null) return new DimensionValue(null, false);
        if (!(raw instanceof String text)) return new DimensionValue(null, true);
        String value = text.trim();
        return value.isEmpty() ? new DimensionValue(null, true) : new DimensionValue(value, false);
    }

    private static String value(Object raw, String fallback) {
        String text = nonEmptyString(raw);
        return text == null ? fallback : text;
    }

    private static String attemptId(String traceId, Map<String, Object> data) {
        String attemptId = nonEmptyString(data.get("attemptId"));
        return attemptId == null ? traceId + ":" + data.getOrDefault("attempt", 1) : attemptId;
    }

    private static String attemptKey(String traceId, String attemptId) {
        return traceId + "\u0000" + attemptId;
    }

    private static String nonEmptyString(Object value) {
        if (!(value instanceof String text) || text.trim().isEmpty()) return null;
        return text;
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> objectMap(Object value) {
        return value instanceof Map<?, ?> map ? (Map<String, Object>) map : Map.of();
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> maps(Object value) {
        return value instanceof List<?> list ? (List<Map<String, Object>>) list : List.of();
    }

    private static Map<String, String> formatTotals(Map<String, BigDecimal> totals) {
        Map<String, String> formatted = new java.util.TreeMap<>();
        totals.forEach((currency, amount) -> formatted.put(currency,
                amount.setScale(12, RoundingMode.UNNECESSARY).toPlainString()));
        return formatted;
    }

    private record DimensionValue(String value, boolean malformed) {}

    private static final class TraceInfo {
        private String taskId;
        private String groupValue;
        private boolean hasStart;
        private boolean hasGroupValue;
        private boolean dimensionConflict;
        private Object endStatus;
        private boolean endSeen;
        private boolean endConflict;
        private boolean cacheHit;

        private TraceInfo(String traceId) {
            this.taskId = traceId;
        }
    }

    private static final class GroupTotals {
        private final String value;
        private int requests;
        private int providerAttempts;
        private int retries;
        private int deniedBeforeDispatch;
        private int localCacheHits;
        private final Map<String, BigDecimal> known = new HashMap<>();
        private int unknownDispatchedAttempts;
        private int conflictingAttempts;

        private GroupTotals(String value) {
            this.value = value;
        }

        private Map<String, Object> toMap() {
            Map<String, Object> result = new LinkedHashMap<>();
            result.put("value", value);
            result.put("requests", requests);
            result.put("providerAttempts", providerAttempts);
            result.put("retries", retries);
            result.put("deniedBeforeDispatch", deniedBeforeDispatch);
            result.put("localCacheHits", localCacheHits);
            result.put("knownModeledSubtotalByCurrency", formatTotals(known));
            result.put("unknownDispatchedAttempts", unknownDispatchedAttempts);
            result.put("conflictingAttempts", conflictingAttempts);
            return result;
        }
    }
}
