package io.gavio.inspector;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import io.gavio.exporters.JsonlRuntimeExporter;
import io.gavio.json.Json;
import java.io.IOException;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class CostAttributionReportTest {

    @Test
    void matchesSharedAttemptLevelProviderFallbackVector() throws IOException {
        Map<String, Object> vector = readAttributionVector();
        Map<String, Object> expected = maps(vector.get("expected")).get(0);
        Map<String, Object> report = CostAttributionReport.build(maps(vector.get("events")),
                String.valueOf(vector.get("groupBy")));
        for (String key : List.of("coverage", "requestCount", "requestsWithGroupValue",
                "requestsWithoutGroupValue", "attemptsWithGroupValue", "attemptsWithoutGroupValue",
                "providerAttempts", "retries", "knownModeledSubtotalByCurrency",
                "attributedKnownSubtotalByCurrency", "unassignedKnownSubtotalByCurrency")) {
            assertSame(expected.get(key), report.get(key), key);
        }
        List<Map<String, Object>> expectedGroups = maps(expected.get("groups"));
        List<Map<String, Object>> actualGroups = groups(report);
        for (int index = 0; index < expectedGroups.size(); index++) {
            Map<String, Object> actual = actualGroups.get(index);
            for (String key : List.of("value", "requests", "providerAttempts", "retries",
                    "knownModeledSubtotalByCurrency")) {
                assertSame(expectedGroups.get(index).get(key), actual.get(key), key);
            }
        }
        assertEquals(expected.get("attempts"), report.get("attempts"));
    }

    @Test
    void groupsKnownCostAcrossTenantsWithExactCurrencyTotals() {
        List<Map<String, Object>> events = new ArrayList<>();
        events.addAll(trace("trace-alpha", Map.of("tenant", "alpha"), List.of(attempt("0.001000000000")), "ok", false));
        events.addAll(trace("trace-beta", Map.of("tenant", "beta"), List.of(attempt("0.002000000000")), "ok", false));

        Map<String, Object> report = CostAttributionReport.build(events, "tenant");
        assertEquals("gavio.cost-attribution.v1", report.get("schemaVersion"));
        assertEquals("complete", report.get("coverage"));
        assertEquals(Map.of("USD", "0.003000000000"), report.get("knownModeledSubtotalByCurrency"));
        assertEquals(Map.of("USD", "0.003000000000"), report.get("attributedKnownSubtotalByCurrency"));
        assertEquals(List.of("alpha", "beta"), groups(report).stream().map(item -> item.get("value")).toList());
    }

    @Test
    void keepsMissingCostUnknownAndReplaySeparate() {
        List<Map<String, Object>> events = new ArrayList<>();
        List<Map<String, Object>> alpha = trace("trace-alpha", Map.of("tenant", "alpha"), List.of(attempt("0.001000000000")), "ok", false);
        List<Map<String, Object>> beta = trace("trace-beta", Map.of("tenant", "beta"), List.of(attempt("0.002000000000")), "ok", false);
        events.addAll(alpha);
        events.addAll(beta);
        events.addAll(trace("trace-missing", null, List.of(attempt("0.003000000000")), "ok", false));
        events.addAll(trace("trace-unknown-price", Map.of("tenant", "alpha"), List.of(unknownAttempt()), "ok", false));
        events.add(new LinkedHashMap<>(beta.get(2)));

        Map<String, Object> report = CostAttributionReport.build(events, "tenant");
        assertEquals(Map.of("USD", "0.006000000000"), report.get("knownModeledSubtotalByCurrency"));
        assertEquals(Map.of("USD", "0.003000000000"), report.get("attributedKnownSubtotalByCurrency"));
        assertEquals(Map.of("USD", "0.003000000000"), report.get("unassignedKnownSubtotalByCurrency"));
        assertEquals(3, report.get("requestsWithGroupValue"));
        assertEquals(1, report.get("requestsWithoutGroupValue"));
        assertEquals(1, report.get("unknownDispatchedAttempts"));
        assertEquals(1, report.get("replayedEventDeliveries"));
        assertEquals("partial", report.get("coverage"));
        assertEquals(1, groups(report).stream().filter(item -> "alpha".equals(item.get("value")))
                .findFirst().orElseThrow().get("unknownDispatchedAttempts"));
    }

    @Test
    void countsBilledRetryAndExcludesConflictingEventReplay() {
        List<Map<String, Object>> retryEvents = trace("trace-retry", Map.of("tenant", "beta"),
                List.of(attempt("0.002000000000"), attempt("0.000500000000")), "ok", false);
        List<Map<String, Object>> replayed = new ArrayList<>(retryEvents);
        replayed.add(new LinkedHashMap<>(retryEvents.get(2)));
        Map<String, Object> retryReport = CostAttributionReport.build(replayed, "tenant");
        assertEquals(2, retryReport.get("providerAttempts"));
        assertEquals(1, retryReport.get("retries"));
        assertEquals(1, retryReport.get("replayedEventDeliveries"));
        assertEquals("0.002500000000", retryReport.get("knownModeledSubtotalUsd"));

        Map<String, Object> conflict = changedAmount(retryEvents.get(2), "0.002100000000");
        List<Map<String, Object>> conflictingEvents = new ArrayList<>(retryEvents.subList(0, 3));
        conflictingEvents.add(conflict);
        Map<String, Object> conflictReport = CostAttributionReport.build(conflictingEvents, "tenant");
        assertEquals(1, conflictReport.get("conflictingEventIds"));
        assertEquals(1, conflictReport.get("conflictingAttempts"));
        assertEquals(Map.of(), conflictReport.get("knownModeledSubtotalByCurrency"));
        assertEquals("partial", conflictReport.get("coverage"));
        assertEquals("conflicting-event-id-payload", maps(conflictReport.get("attempts")).get(0).get("reason"));
    }

    @Test
    void missingAndLiteralUnknownAreDistinctAndRefusalAndCacheStaySeparate() {
        List<Map<String, Object>> events = new ArrayList<>();
        events.addAll(trace("trace-missing", null, List.of(attempt("0.001000000000")), "ok", false));
        events.addAll(trace("trace-literal", Map.of("tenant", "unknown"), List.of(attempt("0.002000000000")), "ok", false));
        events.addAll(trace("trace-malformed", Map.of("tenant", 42), List.of(attempt("0.003000000000")), "ok", false));
        events.addAll(trace("trace-denied", Map.of("tenant", "alpha"), List.of(), "blocked", false));
        events.addAll(trace("trace-cache", Map.of("tenant", "beta"), List.of(), "ok", true));

        Map<String, Object> report = CostAttributionReport.build(events, "tenant");
        List<Map<String, Object>> grouped = groups(report);
        assertEquals(java.util.Arrays.asList(null, "alpha", "beta", "unknown"),
                grouped.stream().map(item -> item.get("value")).toList());
        assertEquals(2, report.get("requestsWithoutGroupValue"));
        assertEquals(1, report.get("malformedDimensionValues"));
        assertEquals(1, report.get("deniedBeforeDispatch"));
        assertEquals(1, report.get("localCacheHits"));
        assertEquals(Map.of("USD", "0.004000000000"), report.get("unassignedKnownSubtotalByCurrency"));
    }

    @Test
    void blankNullMalformedAndLiteralUnknownTenantStayDistinct() {
        List<Map<String, Object>> events = new ArrayList<>();
        events.addAll(trace("trace-missing", null, List.of(attempt("0.001000000000")), "ok", false));
        events.addAll(trace("trace-literal", Map.of("tenant", "unknown"),
                List.of(attempt("0.002000000000")), "ok", false));
        events.addAll(trace("trace-malformed", Map.of("tenant", 42),
                List.of(attempt("0.003000000000")), "ok", false));
        events.addAll(trace("trace-null", object("tenant", null),
                List.of(attempt("0.004000000000")), "ok", false));
        events.addAll(trace("trace-blank", Map.of("tenant", "  "),
                List.of(attempt("0.005000000000")), "ok", false));

        Map<String, Object> report = CostAttributionReport.build(events, "tenant");
        List<Map<String, Object>> grouped = groups(report);
        assertEquals(Arrays.asList(null, "unknown"), grouped.stream().map(item -> item.get("value")).toList());
        assertEquals(4, report.get("requestsWithoutGroupValue"));
        assertEquals(2, report.get("malformedDimensionValues"));
        assertEquals(Map.of("USD", "0.015000000000"), report.get("knownModeledSubtotalByCurrency"));
        assertEquals(Map.of("USD", "0.013000000000"), grouped.get(0).get("knownModeledSubtotalByCurrency"));
    }

    @Test
    void featureAndPseudonymousUserDimensionsAreSupported() {
        Map<String, Object> dimensions = object("tenant", "alpha", "feature", "support-chat", "user", "user-7f2a");
        List<Map<String, Object>> events = trace("trace-feature-user", dimensions,
                List.of(attempt("0.001000000000")), "ok", false);
        assertEquals("support-chat", groups(CostAttributionReport.build(events, "feature")).get(0).get("value"));
        assertEquals("user-7f2a", groups(CostAttributionReport.build(events, "user")).get(0).get("value"));
    }

    @Test
    void jsonlExporterCanBeReopenedWithoutChangingPersistedRows(@TempDir Path tempDir) throws IOException {
        Path path = tempDir.resolve("runtime-events.jsonl");
        List<Map<String, Object>> events = new ArrayList<>();
        events.addAll(trace("trace-alpha", Map.of("tenant", "alpha"),
                List.of(attempt("0.001000000000")), "ok", false));
        events.addAll(trace("trace-beta", Map.of("tenant", "beta"),
                List.of(attempt("0.002000000000")), "ok", false));
        JsonlRuntimeExporter exporter = new JsonlRuntimeExporter(path, false);
        for (Map<String, Object> event : events) {
            Map<String, Object> data = maps(event.get("data")).get(0);
            exporter.exportEvent(new InspectorEvent(
                    String.valueOf(event.get("eventId")),
                    String.valueOf(event.get("traceId")),
                    String.valueOf(event.get("type")),
                    ((Number) event.get("tNs")).longValue(),
                    ((Number) event.get("seq")).intValue(),
                    data));
        }
        String persistedBeforeRead = Files.readString(path);
        List<Map<String, Object>> reopened = new ArrayList<>();
        for (String line : Files.readAllLines(path)) reopened.add(Json.parseObject(line));

        Map<String, Object> report = CostAttributionReport.build(reopened, "tenant");
        Map<String, Object> machineOutput = Json.parseObject(Json.write(report));
        assertEquals("gavio.cost-attribution.v1", machineOutput.get("schemaVersion"));
        assertEquals(Map.of("USD", "0.003000000000"), machineOutput.get("knownModeledSubtotalByCurrency"));
        assertEquals(persistedBeforeRead, Files.readString(path));
        Files.deleteIfExists(path);
    }

    @Test
    void providerAndModelCostsFollowEachDispatchedAttempt() {
        Map<String, Object> primary = attempt("0.001000000000");
        primary.put("provider", "primary");
        primary.put("model", "large");
        Map<String, Object> backup = attempt("0.002000000000");
        backup.put("provider", "backup");
        backup.put("model", "small");
        List<Map<String, Object>> events = trace("trace-fallback", Map.of("tenant", "alpha"),
                List.of(primary, backup), "ok", false);

        Map<String, Object> byProvider = CostAttributionReport.build(events, "provider");
        Map<String, Object> byModel = CostAttributionReport.build(events, "model");
        Map<String, Map<String, Object>> providers = new java.util.HashMap<>();
        for (Map<String, Object> group : groups(byProvider)) providers.put(String.valueOf(group.get("value")), group);
        Map<String, Map<String, Object>> models = new java.util.HashMap<>();
        for (Map<String, Object> group : groups(byModel)) models.put(String.valueOf(group.get("value")), group);
        assertEquals(Map.of("USD", "0.001000000000"), providers.get("primary").get("knownModeledSubtotalByCurrency"));
        assertEquals(Map.of("USD", "0.002000000000"), providers.get("backup").get("knownModeledSubtotalByCurrency"));
        assertEquals(1, providers.get("backup").get("retries"));
        assertEquals(Map.of("USD", "0.001000000000"), models.get("large").get("knownModeledSubtotalByCurrency"));
        assertEquals(Map.of("USD", "0.002000000000"), models.get("small").get("knownModeledSubtotalByCurrency"));
        assertEquals(1, byProvider.get("requestsWithGroupValue"));
        assertEquals(2, byProvider.get("attemptsWithGroupValue"));
        assertEquals(0, byProvider.get("attemptsWithoutGroupValue"));
    }

    @Test
    void middlewareChainUsesTraceEndInterceptorNames() {
        Map<String, Object> report = CostAttributionReport.build(
                trace("trace-chain", Map.of("tenant", "alpha"), List.of(attempt("0.001000000000")), "ok", false),
                "middleware_chain");
        assertEquals("audit", groups(report).get(0).get("value"));
        assertEquals(Map.of("USD", "0.001000000000"),
                maps(groups(report).get(0).get("knownModeledSubtotalByCurrency")).get(0));
    }

    @Test
    void conflictingProviderStartEventIdExcludesAffectedAttempt() {
        List<Map<String, Object>> events = trace("trace-start-conflict", Map.of("tenant", "alpha"),
                List.of(attempt("0.001000000000")), "ok", false);
        Map<String, Object> conflictingStart = new LinkedHashMap<>(events.get(1));
        Map<String, Object> conflictingData = new LinkedHashMap<>(maps(events.get(1).get("data")).get(0));
        conflictingData.put("attemptId", "different-attempt");
        conflictingStart.put("data", conflictingData);
        List<Map<String, Object>> input = new ArrayList<>(events.subList(0, 2));
        input.add(conflictingStart);
        input.addAll(events.subList(2, events.size()));

        Map<String, Object> report = CostAttributionReport.build(input, "tenant");
        assertEquals(1, report.get("conflictingEventIds"));
        assertEquals(1, report.get("conflictingAttempts"));
        assertEquals(Map.of(), report.get("knownModeledSubtotalByCurrency"));
    }

    @Test
    void malformedDimensionContainerIsPartial() {
        List<Map<String, Object>> events = trace("trace-malformed-container", Map.of("tenant", "alpha"),
                List.of(attempt("0.001000000000")), "ok", false);
        maps(events.get(0).get("data")).get(0).put("costDimensions", "alpha");
        Map<String, Object> report = CostAttributionReport.build(events, "tenant");
        assertEquals(1, report.get("malformedDimensionValues"));
        assertEquals(1, report.get("attemptsWithoutGroupValue"));
        assertEquals("partial", report.get("coverage"));
    }

    @Test
    void rejectsUnsupportedDimensions() {
        assertThrows(IllegalArgumentException.class, () -> CostAttributionReport.build(List.of(), "subject_id"));
    }

    private static Map<String, Object> attempt(String amount) {
        return object("status", "priced", "amount", amount, "currency", "USD");
    }

    private static Map<String, Object> unknownAttempt() {
        return object("status", "unknown", "amount", null, "currency", "USD");
    }

    private static List<Map<String, Object>> trace(String traceId, Map<String, Object> dimensions,
            List<Map<String, Object>> attempts, String status, boolean cacheHit) {
        Map<String, Object> startData = object("rootRunId", traceId, "provider", "mock", "model", "dev-model",
                "agentId", "demo-agent", "sessionId", "demo-session", "wallTimeUtc", "2026-12-27T00:00:00+00:00");
        if (dimensions != null) startData.put("costDimensions", dimensions);
        List<Map<String, Object>> events = new ArrayList<>();
        events.add(event(traceId + ":start", traceId, "trace.start", 0, startData));
        int seq = 1;
        for (int index = 0; index < attempts.size(); index++) {
            int attemptNumber = index + 1;
            String attemptId = traceId + ":" + attemptNumber;
            Map<String, Object> spec = attempts.get(index);
            events.add(event(traceId + ":attempt:" + attemptNumber + ":start", traceId,
                    "provider.call.start", seq++, object("provider", spec.getOrDefault("provider", "mock"),
                            "model", spec.getOrDefault("model", "dev-model"),
                            "attempt", attemptNumber, "attemptId", attemptId)));
            String assessmentStatus = String.valueOf(spec.get("status"));
            Map<String, Object> assessment = object("status", assessmentStatus,
                    "model", spec.getOrDefault("model", "dev-model"),
                    "currency", spec.get("currency"), "amount", spec.get("amount"));
            if ("priced".equals(assessmentStatus)) assessment.put("amountUsd", spec.get("amount"));
            else assessment.put("reason", "final-provider-usage-unavailable");
            events.add(event(traceId + ":attempt:" + attemptNumber + ":end", traceId,
                    "provider.call.end", seq++, object("durationUs", 100, "status", "ok",
                            "attempt", attemptNumber, "attemptId", attemptId,
                            "gavioCostAssessment", assessment)));
        }
        events.add(event(traceId + ":end", traceId, "trace.end", seq,
                object("status", status, "latencyMs", 1, "interceptorsFired", List.of("audit"), "cacheHit", cacheHit)));
        return events;
    }

    private static Map<String, Object> event(String id, String trace, String type, int seq, Map<String, Object> data) {
        return object("schemaVersion", "1.0", "eventId", id, "traceId", trace, "type", type,
                "tNs", seq + 1, "seq", seq, "data", data);
    }

    private static Map<String, Object> changedAmount(Map<String, Object> event, String amount) {
        Map<String, Object> changed = new LinkedHashMap<>(event);
        Map<String, Object> data = new LinkedHashMap<>(maps(event.get("data")).get(0));
        Map<String, Object> assessment = new LinkedHashMap<>(maps(data.get("gavioCostAssessment")).get(0));
        assessment.put("amount", amount);
        assessment.put("amountUsd", amount);
        data.put("gavioCostAssessment", assessment);
        changed.put("data", data);
        return changed;
    }

    private static Map<String, Object> object(Object... fields) {
        Map<String, Object> result = new LinkedHashMap<>();
        for (int index = 0; index < fields.length; index += 2) result.put(String.valueOf(fields[index]), fields[index + 1]);
        return result;
    }

    private static void assertSame(Object expected, Object actual, String field) {
        if (expected instanceof Number left && actual instanceof Number right) {
            assertEquals(left.longValue(), right.longValue(), field);
        } else {
            assertEquals(expected, actual, field);
        }
    }

    private static Map<String, Object> readAttributionVector() throws IOException {
        Path current = Path.of("").toAbsolutePath();
        while (current != null) {
            Path candidate = current.resolve("test-vectors/cost-governance/cost-attribution.json");
            if (Files.isRegularFile(candidate)) return Json.parseObject(Files.readString(candidate));
            current = current.getParent();
        }
        throw new IllegalStateException("shared cost attribution vector was not found");
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> groups(Map<String, Object> report) {
        return (List<Map<String, Object>>) report.get("groups");
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> maps(Object value) {
        return value instanceof List<?> list ? (List<Map<String, Object>>) list : List.of((Map<String, Object>) value);
    }
}
