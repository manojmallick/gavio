package io.gavio.vectors;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;

import io.gavio.inspector.InspectorAnalytics;
import io.gavio.json.Json;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.DynamicTest;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestFactory;

/** Shared cross-SDK TaskRecord aggregation vectors (F-AGT-01). */
class TaskRecordVectorsTest {

    private static Path vectorsFile() {
        Path dir = Path.of("").toAbsolutePath();
        while (dir != null) {
            Path candidate = dir.resolve("test-vectors/task-record/task-record.json");
            if (Files.isRegularFile(candidate)) return candidate;
            dir = dir.getParent();
        }
        throw new IllegalStateException("could not locate test-vectors/task-record/task-record.json");
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> cases() throws IOException {
        Map<String, Object> root = Json.parseObject(Files.readString(vectorsFile()));
        return (List<Map<String, Object>>) (List<?>) root.get("cases");
    }

    @TestFactory
    @SuppressWarnings("unchecked")
    List<DynamicTest> taskRecordVectors() throws IOException {
        List<DynamicTest> tests = new ArrayList<>();
        for (Map<String, Object> testCase : cases()) {
            tests.add(DynamicTest.dynamicTest(String.valueOf(testCase.get("id")), () -> {
                List<Map<String, Object>> summaries = (List<Map<String, Object>>) (List<?>) testCase.get("summaries");
                Map<String, Object> expected = (Map<String, Object>) testCase.get("expected");
                assertEquals(List.of(expected), InspectorAnalytics.buildTaskRecords(summaries));
            }));
        }
        return tests;
    }

    @Test
    void taskRecordDoesNotCopyContentFields() {
        Map<String, Object> summary = Map.of(
                "traceId", "trace-privacy",
                "status", "ok",
                "prompt", "sensitive prompt",
                "content", "sensitive response",
                "toolCalls", List.of(Map.of(
                        "name", "lookup", "arguments", Map.of("secret", "sensitive-value"))));
        String encoded = Json.write(InspectorAnalytics.buildTaskRecords(List.of(summary)));
        assertFalse(encoded.contains("sensitive"));
        assertFalse(encoded.contains("arguments"));
    }
}
