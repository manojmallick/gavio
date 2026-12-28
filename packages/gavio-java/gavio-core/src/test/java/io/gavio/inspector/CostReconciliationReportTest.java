package io.gavio.inspector;

import static org.junit.jupiter.api.Assertions.assertEquals;

import io.gavio.json.Json;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

class CostReconciliationReportTest {

    @Test
    void partialAndLateSettlementMatchTheSharedVector() throws IOException {
        Map<String, Object> vector = readVector();
        String taskId = String.valueOf(vector.get("taskId"));
        List<Map<String, Object>> partialEvents = maps(vector.get("partialEvents"));
        Map<String, Object> partial = CostReconciliationReport.build(partialEvents, taskId);
        assertFields(partial, map(vector.get("expectedPartial")));
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> attempts = (List<Map<String, Object>>) partial.get("attempts");
        Map<String, Object> priced = attempts.stream().filter(item -> "trace-r1:1".equals(item.get("attemptId"))).findFirst().orElseThrow();
        assertEquals("sha256:0384e41711e35a526abe91c8b472857be6f13eb9b23c400b252bd4c0b4449944", priced.get("rateCardDigest"));
        assertEquals("dev-model", priced.get("requestedModel"));
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> components = (List<Map<String, Object>>) priced.get("rateComponents");
        assertEquals(1000L, ((Number) components.get(0).get("tokens")).longValue());

        List<Map<String, Object>> finalEvents = new ArrayList<>(partialEvents);
        finalEvents.addAll(maps(vector.get("lateEvents")));
        finalEvents.addAll(maps(vector.get("lateEvents")));
        assertFields(CostReconciliationReport.build(finalEvents, taskId), map(vector.get("expectedFinal")));
    }

    @Test
    void conflictIsVisibleAndDoesNotInflateSubtotal() throws IOException {
        Map<String, Object> vector = readVector();
        List<Map<String, Object>> events = new ArrayList<>(maps(vector.get("partialEvents")));
        events.addAll(maps(vector.get("lateEvents")));
        Map<String, Object> conflict = new LinkedHashMap<>();
        conflict.put("eventId", "r6-a5-conflict");
        conflict.put("traceId", "trace-r6");
        conflict.put("type", "provider.call.end");
        conflict.put("seq", 5);
        conflict.put("data", Map.of(
                "status", "ok",
                "attempt", 1,
                "attemptId", "trace-r6:1",
                "gavioCostAssessment", Map.of(
                        "status", "priced",
                        "model", "dev-model",
                        "currency", "USD",
                        "amount", "0.000281000000")));
        events.add(conflict);
        Map<String, Object> result = CostReconciliationReport.build(events, String.valueOf(vector.get("taskId")));
        assertEquals("partial", result.get("coverage"));
        assertEquals(1, result.get("conflictingAttempts"));
        assertEquals("0.009460000000", result.get("knownModeledSubtotalUsd"));
    }

    @Test
    void reusedEventIdWithConflictingFinalAmountIsFlagged() throws IOException {
        Map<String, Object> vector = readVector();
        List<Map<String, Object>> events = new ArrayList<>(maps(vector.get("partialEvents")));
        events.addAll(maps(vector.get("lateEvents")));
        Map<String, Object> conflict = new LinkedHashMap<>();
        conflict.put("eventId", "r6-a5-late");
        conflict.put("traceId", "trace-r6");
        conflict.put("type", "provider.call.end");
        conflict.put("seq", 5);
        conflict.put("data", Map.of(
                "status", "ok",
                "attempt", 1,
                "attemptId", "trace-r6:1",
                "gavioCostAssessment", Map.of(
                        "status", "priced",
                        "model", "dev-model",
                        "currency", "USD",
                        "amount", "0.000281000000")));
        events.add(conflict);
        Map<String, Object> result = CostReconciliationReport.build(events, String.valueOf(vector.get("taskId")));
        assertEquals("partial", result.get("coverage"));
        assertEquals(1, result.get("conflictingAttempts"));
        assertEquals("0.009460000000", result.get("knownModeledSubtotalUsd"));
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> attempts = (List<Map<String, Object>>) result.get("attempts");
        Map<String, Object> disputed = attempts.stream()
                .filter(item -> "trace-r6:1".equals(item.get("attemptId"))).findFirst().orElseThrow();
        assertEquals("conflicting-event-id-payload", disputed.get("reason"));
    }

    @Test
    void reusedEventIdWithConflictingProviderStartIsFlagged() {
        List<Map<String, Object>> events = List.of(
                event("s", "t", "trace.start", 0, Map.of("rootRunId", "task")),
                event("p-start", "t", "provider.call.start", 1,
                        Map.of("attempt", 1, "attemptId", "t:1", "provider", "mock", "model", "dev")),
                event("p-start", "t", "provider.call.start", 2,
                        Map.of("attempt", 2, "attemptId", "t:2", "provider", "backup", "model", "dev")),
                event("p-end", "t", "provider.call.end", 3,
                        Map.of("status", "ok", "attempt", 1, "attemptId", "t:1",
                                "gavioCostAssessment", Map.of("status", "priced", "model", "dev",
                                        "currency", "USD", "amount", "0.001000000000"))));
        Map<String, Object> report = CostReconciliationReport.build(events, "task");
        assertEquals(1, report.get("conflictingAttempts"));
        assertEquals(Map.of(), report.get("knownModeledSubtotalByCurrency"));
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> attempts = (List<Map<String, Object>>) report.get("attempts");
        assertEquals("conflicting-event-id-payload", attempts.get(0).get("reason"));
    }

    @Test
    void attemptIdsAreScopedToTheirTrace() {
        List<Map<String, Object>> events = new ArrayList<>();
        for (String traceId : List.of("trace-a", "trace-b")) {
            String amount = "trace-a".equals(traceId) ? "0.001000000000" : "0.002000000000";
            events.add(event(traceId + ":start", traceId, "trace.start", 0, Map.of("rootRunId", "task")));
            events.add(event(traceId + ":call-start", traceId, "provider.call.start", 1,
                    Map.of("attempt", 1, "attemptId", "shared-attempt-id", "provider", "mock", "model", "dev")));
            events.add(event(traceId + ":call-end", traceId, "provider.call.end", 2,
                    Map.of("status", "ok", "attempt", 1, "attemptId", "shared-attempt-id",
                            "gavioCostAssessment", Map.of("status", "priced", "model", "dev",
                                    "currency", "USD", "amount", amount))));
        }
        Map<String, Object> report = CostReconciliationReport.build(events, "task");
        assertEquals(2, report.get("providerAttempts"));
        assertEquals("0.003000000000", report.get("knownModeledSubtotalUsd"));
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> attempts = (List<Map<String, Object>>) report.get("attempts");
        assertEquals(List.of("trace-a", "trace-b"),
                attempts.stream().map(item -> item.get("traceId")).toList());
    }

    @Test
    void blockedTraceWithProviderDispatchIsNotCountedAsPreDispatchDenial() {
        List<Map<String, Object>> events = List.of(
                event("s", "t", "trace.start", 0, Map.of("rootRunId", "task")),
                event("p-start", "t", "provider.call.start", 1,
                        Map.of("attempt", 1, "attemptId", "t:1", "provider", "mock", "model", "dev")),
                event("p-end", "t", "provider.call.end", 2,
                        Map.of("status", "ok", "attempt", 1, "attemptId", "t:1",
                                "gavioCostAssessment", Map.of("status", "priced", "model", "dev",
                                        "currency", "USD", "amount", "0.000000000001"))),
                event("t-end", "t", "trace.end", 3, Map.of("rootRunId", "task", "status", "blocked")));
        Map<String, Object> report = CostReconciliationReport.build(events, "task");
        assertEquals(0L, report.get("deniedBeforeDispatch"));
        assertEquals("supplied-event-window", report.get("evidenceScope"));
    }

    private static void assertFields(Map<String, Object> actual, Map<String, Object> expected) {
        expected.forEach((key, value) -> {
            Object observed = actual.get(key);
            if (value instanceof Number left && observed instanceof Number right) {
                assertEquals(left.longValue(), right.longValue(), key);
            } else {
                assertEquals(value, observed, key);
            }
        });
    }

    private static Map<String, Object> event(String id, String trace, String type,
            int seq, Map<String, Object> data) {
        return Map.of("eventId", id, "traceId", trace, "type", type, "seq", seq, "data", data);
    }

    private static Map<String, Object> readVector() throws IOException {
        Path current = Path.of("").toAbsolutePath();
        while (current != null) {
            Path candidate = current.resolve("test-vectors/cost-governance/task-reconciliation.json");
            if (Files.isRegularFile(candidate)) return Json.parseObject(Files.readString(candidate));
            current = current.getParent();
        }
        throw new IllegalStateException("shared reconciliation vector was not found");
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> map(Object value) {
        return (Map<String, Object>) value;
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> maps(Object value) {
        return ((List<Object>) value).stream().map(item -> (Map<String, Object>) item).toList();
    }
}
