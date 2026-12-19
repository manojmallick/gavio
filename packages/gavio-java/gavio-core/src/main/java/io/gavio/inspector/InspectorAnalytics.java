package io.gavio.inspector;

import java.time.LocalDateTime;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.time.format.DateTimeParseException;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.Deque;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Aggregations over trace summaries — DAG, sessions, stats (F-OBS-10 / F-DX-08).
 *
 * <p>Pure static functions over the summary maps produced by {@link RingBuffer}.
 * Ported from the Python reference ({@code gavio/inspector/analytics.py}) so the
 * JSON shapes stay identical across SDKs: nearest-rank percentiles, cycle-safe
 * DAG walks, 4dp rate rounding and 8dp cost rounding. All returned structures
 * are {@link LinkedHashMap}/{@link ArrayList} compositions ready for
 * {@link io.gavio.json.Json#write}.
 */
public final class InspectorAnalytics {

    /** group_by query values mapped to the summary field they group on. */
    private static final Map<String, String> GROUP_BY_FIELDS = new LinkedHashMap<>();

    static {
        GROUP_BY_FIELDS.put("provider", "provider");
        GROUP_BY_FIELDS.put("model", "model");
        GROUP_BY_FIELDS.put("agent_id", "agentId");
        GROUP_BY_FIELDS.put("session_id", "sessionId");
        GROUP_BY_FIELDS.put("feature", "feature");
        GROUP_BY_FIELDS.put("tenant", "tenant");
        GROUP_BY_FIELDS.put("user", "user");
        GROUP_BY_FIELDS.put("endpoint", "endpoint");
        GROUP_BY_FIELDS.put("environment", "environment");
        GROUP_BY_FIELDS.put("workflow", "workflow");
        GROUP_BY_FIELDS.put("tool", "tool");
        GROUP_BY_FIELDS.put("middleware_chain", "middlewareChain");
    }

    private InspectorAnalytics() {
    }

    /** Aggregate trace summaries into content-free records keyed by root run id (F-AGT-01). */
    public static List<Map<String, Object>> buildTaskRecords(List<Map<String, Object>> summaries) {
        Map<String, Map<String, Object>> byId = new LinkedHashMap<>();
        for (Map<String, Object> summary : summaries) {
            if (summary.get("traceId") instanceof String traceId && !traceId.isEmpty()) {
                byId.put(traceId, summary);
            }
        }
        Map<String, String> roots = new LinkedHashMap<>();
        Map<String, Map<String, Object>> tasks = new LinkedHashMap<>();
        for (Map<String, Object> summary : summaries) {
            String root = resolveRootRunId(summary, byId, roots);
            if (root == null) {
                continue;
            }
            Map<String, Object> task = tasks.computeIfAbsent(root, id -> {
                Map<String, Object> t = new LinkedHashMap<>();
                t.put("schemaVersion", "1.0");
                t.put("rootRunId", id);
                t.put("traceIds", new ArrayList<String>());
                t.put("agentIds", new ArrayList<String>());
                t.put("sessionIds", new ArrayList<String>());
                t.put("outcome", "ok");
                t.put("callCount", 0L);
                t.put("okCount", 0L);
                t.put("errorCount", 0L);
                t.put("blockedCount", 0L);
                t.put("totalCostUsd", 0.0);
                t.put("tokens", new LinkedHashMap<String, Object>(Map.of(
                        "prompt", 0L, "completion", 0L, "total", 0L)));
                t.put("totalLatencyMs", 0L);
                t.put("retryCount", 0L);
                t.put("toolCallCount", 0L);
                t.put("toolCallsByName", new LinkedHashMap<String, Long>());
                t.put("_statuses", new ArrayList<String>());
                return t;
            });
            String traceId = asString(summary.get("traceId"));
            addUnique((List<String>) task.get("traceIds"), traceId);
            addUnique((List<String>) task.get("agentIds"), firstString(summary, "agentId", "agent_id"));
            addUnique((List<String>) task.get("sessionIds"), firstString(summary, "sessionId", "session_id"));

            String status = firstString(summary, "status");
            status = status == null ? "ok" : status.toLowerCase();
            if ("success".equals(status)) status = "ok";
            if (!List.of("ok", "running", "pending", "error", "blocked").contains(status)) status = "error";
            ((List<String>) task.get("_statuses")).add(status);
            task.put("callCount", asLong(task.get("callCount")) + 1L);
            if ("ok".equals(status)) task.put("okCount", asLong(task.get("okCount")) + 1L);
            if ("error".equals(status)) task.put("errorCount", asLong(task.get("errorCount")) + 1L);
            if ("blocked".equals(status)) task.put("blockedCount", asLong(task.get("blockedCount")) + 1L);
            task.put("totalCostUsd", asDouble(task.get("totalCostUsd")) + asDouble(firstValue(summary, "costUsd", "cost_usd")));
            task.put("totalLatencyMs", asLong(task.get("totalLatencyMs")) + asLong(firstValue(summary, "latencyMs", "latency_ms")));
            task.put("retryCount", asLong(task.get("retryCount")) + asLong(firstValue(summary, "retryCount", "retry_count")));

            Object usageObj = firstValue(summary, "usage", "tokenUsage", "token_usage");
            if (usageObj instanceof Map<?, ?> usage) {
                @SuppressWarnings("unchecked")
                Map<String, Object> tokens = (Map<String, Object>) task.get("tokens");
                long prompt = asLong(firstValue(usage, "promptTokens", "prompt_tokens"));
                long completion = asLong(firstValue(usage, "completionTokens", "completion_tokens"));
                tokens.put("prompt", asLong(tokens.get("prompt")) + prompt);
                tokens.put("completion", asLong(tokens.get("completion")) + completion);
            }

            @SuppressWarnings("unchecked")
            Map<String, Long> toolsByName = (Map<String, Long>) task.get("toolCallsByName");
            Object callsObj = firstValue(summary, "toolCalls", "tool_calls");
            if (callsObj instanceof List<?> calls) {
                for (Object call : calls) {
                    String name = call instanceof String s ? s
                            : call instanceof Map<?, ?> m ? asString(m.get("name")) : null;
                    if (name != null && !name.isEmpty()) {
                        task.put("toolCallCount", asLong(task.get("toolCallCount")) + 1L);
                        toolsByName.merge(name, 1L, Long::sum);
                    }
                }
            } else {
                task.put("toolCallCount", asLong(task.get("toolCallCount"))
                        + asLong(firstValue(summary, "toolCallCount", "tool_call_count")));
                Object byNameObj = firstValue(summary, "toolCallsByName", "tool_calls_by_name");
                if (byNameObj instanceof Map<?, ?> byName) {
                    for (Map.Entry<?, ?> entry : byName.entrySet()) {
                        if (entry.getKey() instanceof String name) {
                            toolsByName.merge(name, asLong(entry.getValue()), Long::sum);
                        }
                    }
                }
            }
        }

        List<Map<String, Object>> out = new ArrayList<>();
        for (Map<String, Object> task : tasks.values()) {
            @SuppressWarnings("unchecked")
            List<String> statuses = (List<String>) task.remove("_statuses");
            boolean running = statuses.stream().anyMatch(s -> s.equals("running") || s.equals("pending"));
            boolean failed = statuses.stream().anyMatch(s -> s.equals("error") || s.equals("blocked"));
            if (running) task.put("outcome", "running");
            else if (failed) task.put("outcome", statuses.contains("ok") ? "partial_error"
                    : statuses.contains("error") ? "error" : "blocked");
            task.put("totalCostUsd", round8(asDouble(task.get("totalCostUsd"))));
            @SuppressWarnings("unchecked")
            Map<String, Object> tokens = (Map<String, Object>) task.get("tokens");
            tokens.put("total", asLong(tokens.get("prompt")) + asLong(tokens.get("completion")));
            @SuppressWarnings("unchecked")
            Map<String, Long> unsorted = (Map<String, Long>) task.get("toolCallsByName");
            Map<String, Long> sorted = new LinkedHashMap<>();
            unsorted.keySet().stream().sorted().forEach(name -> sorted.put(name, unsorted.get(name)));
            task.put("toolCallsByName", sorted);
            out.add(task);
        }
        return out;
    }

    private static String resolveRootRunId(
            Map<String, Object> summary,
            Map<String, Map<String, Object>> byId,
            Map<String, String> roots) {
        String traceId = asString(summary.get("traceId"));
        if (traceId == null || traceId.isEmpty()) return null;
        List<String> chain = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        Map<String, Object> current = summary;
        String root;
        while (true) {
            String currentId = asString(current.get("traceId"));
            if (currentId == null || currentId.isEmpty()) { root = traceId; break; }
            if (roots.containsKey(currentId)) { root = roots.get(currentId); break; }
            if (!seen.add(currentId)) { root = seen.stream().min(String::compareTo).orElse(currentId); break; }
            chain.add(currentId);
            root = firstString(current, "rootRunId", "root_run_id", "runId", "run_id");
            if (root != null) break;
            String parent = firstString(current, "parentTraceId", "parent_trace_id");
            if (parent == null) { root = currentId; break; }
            Map<String, Object> parentSummary = byId.get(parent);
            if (parentSummary == null) { root = parent; break; }
            current = parentSummary;
        }
        for (String id : chain) roots.put(id, root);
        return root;
    }

    private static void addUnique(List<String> values, String value) {
        if (value != null && !value.isEmpty() && !values.contains(value)) values.add(value);
    }

    private static String asString(Object value) {
        return value instanceof String s && !s.isEmpty() ? s : null;
    }

    private static String firstString(Map<String, Object> map, String... keys) {
        for (String key : keys) {
            String value = asString(map.get(key));
            if (value != null) return value;
        }
        return null;
    }

    private static Object firstValue(Map<?, ?> map, String... keys) {
        for (String key : keys) if (map.containsKey(key)) return map.get(key);
        return null;
    }

    /** Group summaries by sessionId — trace counts, cost, duration, agents. */
    public static List<Map<String, Object>> buildSessions(List<Map<String, Object>> summaries) {
        Map<String, Map<String, Object>> sessions = new LinkedHashMap<>();
        for (Map<String, Object> s : summaries) {
            Object sessionIdObj = s.get("sessionId");
            if (!(sessionIdObj instanceof String sessionId) || sessionId.isEmpty()) {
                continue;
            }
            Map<String, Object> entry = sessions.computeIfAbsent(sessionId, id -> {
                Map<String, Object> e = new LinkedHashMap<>();
                e.put("sessionId", id);
                e.put("traces", 0L);
                e.put("errors", 0L);
                e.put("totalCostUsd", 0.0);
                e.put("totalLatencyMs", 0L);
                e.put("agents", new ArrayList<String>());
                e.put("firstWallTimeUtc", s.get("wallTimeUtc"));
                e.put("lastWallTimeUtc", s.get("wallTimeUtc"));
                return e;
            });
            entry.put("traces", asLong(entry.get("traces")) + 1);
            if (isErrorStatus(s.get("status"))) {
                entry.put("errors", asLong(entry.get("errors")) + 1);
            }
            entry.put("totalCostUsd", round8(asDouble(entry.get("totalCostUsd")) + asDouble(s.get("costUsd"))));
            entry.put("totalLatencyMs", asLong(entry.get("totalLatencyMs")) + asLong(s.get("latencyMs")));
            @SuppressWarnings("unchecked")
            List<String> agents = (List<String>) entry.get("agents");
            if (s.get("agentId") instanceof String agent && !agent.isEmpty() && !agents.contains(agent)) {
                agents.add(agent);
            }
            if (s.get("wallTimeUtc") != null) {
                entry.put("lastWallTimeUtc", s.get("wallTimeUtc"));
            }
        }
        return new ArrayList<>(sessions.values());
    }

    /**
     * Agent call graph from parentTraceId links, with subtree rollups.
     *
     * <p>Select nodes by {@code sessionId} or by {@code root} trace id (the root
     * plus every descendant, cycle-safe). Returns null when {@code root} is given
     * but unknown.
     */
    public static Map<String, Object> buildDag(
            List<Map<String, Object>> summaries, String root, String sessionId) {
        Map<String, Map<String, Object>> byId = new LinkedHashMap<>();
        Map<String, List<String>> children = new LinkedHashMap<>();
        for (Map<String, Object> s : summaries) {
            byId.put((String) s.get("traceId"), s);
            if (s.get("parentTraceId") instanceof String parent && !parent.isEmpty()) {
                children.computeIfAbsent(parent, k -> new ArrayList<>()).add((String) s.get("traceId"));
            }
        }

        List<String> selected = new ArrayList<>();
        if (sessionId != null) {
            for (Map<String, Object> s : summaries) {
                if (sessionId.equals(s.get("sessionId"))) {
                    selected.add((String) s.get("traceId"));
                }
            }
        } else {
            if (!byId.containsKey(root)) {
                return null;
            }
            Deque<String> stack = new ArrayDeque<>();
            Set<String> seen = new HashSet<>();
            stack.push(root);
            while (!stack.isEmpty()) {
                String traceId = stack.pop();
                if (!seen.add(traceId)) {
                    continue; // defensive: a parentTraceId cycle must not hang us
                }
                selected.add(traceId);
                for (String child : children.getOrDefault(traceId, List.of())) {
                    stack.push(child);
                }
            }
        }

        Set<String> nodeSet = new HashSet<>(selected);
        List<Map<String, Object>> nodes = new ArrayList<>();
        for (String traceId : selected) {
            Map<String, Object> s = byId.get(traceId);
            if (s == null) {
                continue;
            }
            Map<String, Object> node = new LinkedHashMap<>();
            node.put("traceId", traceId);
            node.put("parentTraceId", s.get("parentTraceId"));
            node.put("agentId", s.get("agentId"));
            node.put("sessionId", s.get("sessionId"));
            node.put("provider", s.get("provider"));
            node.put("model", s.get("model"));
            node.put("status", s.get("status"));
            node.put("latencyMs", s.get("latencyMs"));
            node.put("costUsd", s.get("costUsd"));
            node.put("cacheHit", s.get("cacheHit"));
            node.put("wallTimeUtc", s.get("wallTimeUtc"));
            node.put("subtree", subtree(traceId, byId, children, nodeSet, new HashSet<>()));
            nodes.add(node);
        }

        List<Map<String, Object>> edges = new ArrayList<>();
        for (String traceId : selected) {
            Map<String, Object> s = byId.get(traceId);
            if (s != null && s.get("parentTraceId") instanceof String parent && nodeSet.contains(parent)) {
                Map<String, Object> edge = new LinkedHashMap<>();
                edge.put("from", parent);
                edge.put("to", traceId);
                edges.add(edge);
            }
        }

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("nodes", nodes);
        out.put("edges", edges);
        return out;
    }

    /** Rollup of one node plus all descendants inside the node set (cycle-safe). */
    private static Map<String, Object> subtree(
            String traceId,
            Map<String, Map<String, Object>> byId,
            Map<String, List<String>> children,
            Set<String> nodeSet,
            Set<String> seen) {
        seen.add(traceId);
        Map<String, Object> s = byId.get(traceId);
        long traces = 1;
        long errors = isErrorStatus(s.get("status")) ? 1 : 0;
        double costUsd = asDouble(s.get("costUsd"));
        long latencyMs = asLong(s.get("latencyMs"));
        for (String child : children.getOrDefault(traceId, List.of())) {
            if (nodeSet.contains(child) && !seen.contains(child)) {
                Map<String, Object> childRollup = subtree(child, byId, children, nodeSet, seen);
                traces += asLong(childRollup.get("traces"));
                errors += asLong(childRollup.get("errors"));
                costUsd += asDouble(childRollup.get("costUsd"));
                latencyMs += asLong(childRollup.get("latencyMs"));
            }
        }
        Map<String, Object> rollup = new LinkedHashMap<>();
        rollup.put("traces", traces);
        rollup.put("errors", errors);
        rollup.put("costUsd", round8(costUsd));
        rollup.put("latencyMs", latencyMs);
        return rollup;
    }

    /**
     * RED aggregates: rate, errors, latency percentiles, tokens, cost, cache, PII.
     *
     * @throws IllegalArgumentException for an unknown {@code groupBy} or an
     *     unparsable {@code since} timestamp.
     */
    public static Map<String, Object> buildStats(
            List<Map<String, Object>> summaries, String groupBy, String since) {
        if (groupBy != null && !GROUP_BY_FIELDS.containsKey(groupBy)) {
            throw new IllegalArgumentException(
                    "group_by must be one of " + GROUP_BY_FIELDS.keySet());
        }
        List<Map<String, Object>> filtered = summaries;
        if (since != null) {
            OffsetDateTime sinceAt = parseIso(since);
            filtered = new ArrayList<>();
            for (Map<String, Object> s : summaries) {
                if (s.get("wallTimeUtc") instanceof String wall
                        && !parseIso(wall).isBefore(sinceAt)) {
                    filtered.add(s);
                }
            }
        }

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("total", aggregate(filtered));
        if (groupBy != null) {
            String field = GROUP_BY_FIELDS.get(groupBy);
            Map<String, List<Map<String, Object>>> groups = new LinkedHashMap<>();
            for (Map<String, Object> s : filtered) {
                groups.computeIfAbsent(groupKey(s, groupBy), k -> new ArrayList<>()).add(s);
            }
            Map<String, Object> aggregated = new LinkedHashMap<>();
            for (Map.Entry<String, List<Map<String, Object>>> e : groups.entrySet()) {
                aggregated.put(e.getKey(), aggregate(e.getValue()));
            }
            out.put("groups", aggregated);
        }
        return out;
    }

    /** Cost intelligence rollup: spend, retries, cache savings and top dimensions. */
    public static Map<String, Object> buildCostReport(
            List<Map<String, Object>> summaries, String groupBy, String since) {
        if (groupBy != null && !GROUP_BY_FIELDS.containsKey(groupBy)) {
            throw new IllegalArgumentException(
                    "group_by must be one of " + GROUP_BY_FIELDS.keySet());
        }
        List<Map<String, Object>> filtered = summaries;
        if (since != null) {
            OffsetDateTime sinceAt = parseIso(since);
            filtered = new ArrayList<>();
            for (Map<String, Object> s : summaries) {
                if (s.get("wallTimeUtc") instanceof String wall
                        && !parseIso(wall).isBefore(sinceAt)) {
                    filtered.add(s);
                }
            }
        }

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("total", aggregate(filtered));
        out.put("topSpend", topSpend(filtered));
        out.put("tasks", buildTaskRecords(filtered));
        if (groupBy != null) {
            Map<String, List<Map<String, Object>>> groups = new LinkedHashMap<>();
            for (Map<String, Object> s : filtered) {
                groups.computeIfAbsent(groupKey(s, groupBy), k -> new ArrayList<>()).add(s);
            }
            Map<String, Object> aggregated = new LinkedHashMap<>();
            for (Map.Entry<String, List<Map<String, Object>>> e : groups.entrySet()) {
                aggregated.put(e.getKey(), aggregate(e.getValue()));
            }
            out.put("groups", aggregated);
        }
        return out;
    }

    private static Map<String, Object> aggregate(List<Map<String, Object>> summaries) {
        List<Long> latencies = new ArrayList<>();
        long errors = 0;
        long cacheHits = 0;
        long prompt = 0;
        long completion = 0;
        double costUsd = 0.0;
        long retryCount = 0;
        double retryOverheadUsd = 0.0;
        double cacheSavingsUsd = 0.0;
        Map<String, Long> pii = new LinkedHashMap<>();
        Map<String, Long> drift = new LinkedHashMap<>();
        for (Map<String, Object> s : summaries) {
            if (s.get("latencyMs") instanceof Number latency) {
                latencies.add(latency.longValue());
            }
            if (isErrorStatus(s.get("status"))) {
                errors++;
            }
            if (Boolean.TRUE.equals(s.get("cacheHit"))) {
                cacheHits++;
            }
            if (s.get("usage") instanceof Map<?, ?> usage) {
                prompt += asLong(usage.get("promptTokens"));
                completion += asLong(usage.get("completionTokens"));
            }
            if (s.get("piiEntityTypes") instanceof List<?> types) {
                for (Object type : types) {
                    pii.merge(String.valueOf(type), 1L, Long::sum);
                }
            }
            if (s.get("driftAlerts") instanceof List<?> metrics) {
                for (Object metric : metrics) {
                    drift.merge(String.valueOf(metric), 1L, Long::sum);
                }
            }
            costUsd += asDouble(s.get("costUsd"));
            retryCount += asLong(s.get("retryCount"));
            retryOverheadUsd += asDouble(s.get("retryOverheadUsd"));
            cacheSavingsUsd += asDouble(s.get("cacheSavingsUsd"));
        }
        latencies.sort(Comparator.naturalOrder());
        int n = summaries.size();

        Map<String, Object> latencyMs = new LinkedHashMap<>();
        latencyMs.put("p50", percentile(latencies, 50));
        latencyMs.put("p95", percentile(latencies, 95));
        latencyMs.put("p99", percentile(latencies, 99));

        Map<String, Object> tokens = new LinkedHashMap<>();
        tokens.put("prompt", prompt);
        tokens.put("completion", completion);
        tokens.put("total", prompt + completion);

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("requests", (long) n);
        out.put("errors", errors);
        out.put("errorRate", n == 0 ? 0.0 : round4(errors / (double) n));
        out.put("latencyMs", latencyMs);
        out.put("tokens", tokens);
        out.put("costUsd", round8(costUsd));
        out.put("averageCostUsd", n == 0 ? 0.0 : round8(costUsd / n));
        out.put("cacheHits", cacheHits);
        out.put("cacheHitRate", n == 0 ? 0.0 : round4(cacheHits / (double) n));
        out.put("retryCount", retryCount);
        out.put("retryOverheadUsd", round8(retryOverheadUsd));
        out.put("cacheSavingsUsd", round8(cacheSavingsUsd));
        out.put("piiDetections", pii);
        out.put("driftAlerts", drift);
        return out;
    }

    private static Map<String, Object> topSpend(List<Map<String, Object>> summaries) {
        Map<String, Object> out = new LinkedHashMap<>();
        for (String dimension : GROUP_BY_FIELDS.keySet()) {
            Map<String, Map<String, Object>> groups = new LinkedHashMap<>();
            for (Map<String, Object> s : summaries) {
                String key = groupKey(s, dimension);
                Map<String, Object> entry = groups.computeIfAbsent(key, k -> {
                    Map<String, Object> e = new LinkedHashMap<>();
                    e.put("key", k);
                    e.put("requests", 0L);
                    e.put("costUsd", 0.0);
                    return e;
                });
                entry.put("requests", asLong(entry.get("requests")) + 1L);
                entry.put("costUsd", round8(asDouble(entry.get("costUsd")) + asDouble(s.get("costUsd"))));
            }
            List<Map<String, Object>> ranked = new ArrayList<>(groups.values());
            ranked.sort((a, b) -> {
                int byCost = Double.compare(asDouble(b.get("costUsd")), asDouble(a.get("costUsd")));
                if (byCost != 0) {
                    return byCost;
                }
                int byRequests = Long.compare(asLong(b.get("requests")), asLong(a.get("requests")));
                if (byRequests != 0) {
                    return byRequests;
                }
                return String.valueOf(a.get("key")).compareTo(String.valueOf(b.get("key")));
            });
            out.put(dimension, ranked.subList(0, Math.min(5, ranked.size())));
        }
        return out;
    }

    private static String groupKey(Map<String, Object> summary, String groupBy) {
        Object value = summary.get(GROUP_BY_FIELDS.get(groupBy));
        if (value == null || "".equals(value)) {
            return "unknown";
        }
        return String.valueOf(value);
    }

    /** Nearest-rank percentile over an ascending list; null when empty. */
    static Long percentile(List<Long> sortedValues, int pct) {
        if (sortedValues.isEmpty()) {
            return null;
        }
        int rank = Math.max(1, (int) Math.ceil(pct / 100.0 * sortedValues.size()));
        return sortedValues.get(rank - 1);
    }

    /** Parse an ISO timestamp with or without a zone offset (naive = UTC). */
    private static OffsetDateTime parseIso(String value) {
        try {
            return OffsetDateTime.parse(value);
        } catch (DateTimeParseException withOffset) {
            try {
                return LocalDateTime.parse(value).atOffset(ZoneOffset.UTC);
            } catch (DateTimeParseException e) {
                throw new IllegalArgumentException("invalid ISO timestamp: " + value);
            }
        }
    }

    private static boolean isErrorStatus(Object status) {
        return "error".equals(status) || "blocked".equals(status);
    }

    private static long asLong(Object value) {
        return value instanceof Number n ? n.longValue() : 0L;
    }

    private static double asDouble(Object value) {
        return value instanceof Number n ? n.doubleValue() : 0.0;
    }

    private static double round4(double v) {
        return Math.round(v * 1e4) / 1e4;
    }

    private static double round8(double v) {
        return Math.round(v * 1e8) / 1e8;
    }
}
