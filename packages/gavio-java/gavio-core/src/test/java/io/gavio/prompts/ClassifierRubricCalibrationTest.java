package io.gavio.prompts;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import io.gavio.json.CanonicalJson;
import io.gavio.json.Json;
import io.gavio.types.Message;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;

class ClassifierRubricCalibrationTest {

    @Test
    @SuppressWarnings("unchecked")
    void sharedVectorsCalibrateRubricAndKnownBadPassFails() throws Exception {
        Map<String, Object> vectors = loadVectors();
        List<Map<String, Object>> cases = (List<Map<String, Object>>) vectors.get("cases");
        for (Map<String, Object> vector : cases) {
            ClassifierRubric rubric = ClassifierRubric.fromMap((Map<String, Object>) vector.get("rubric"));
            assertEquals(CanonicalJson.write(vector.get("rubric")), CanonicalJson.write(rubric.toMap()));
            Map<String, Map<String, Object>> responsesByCase = new LinkedHashMap<>();
            for (Map<String, Object> item : (List<Map<String, Object>>) vector.get("responses")) {
                responsesByCase.put((String) item.get("caseId"), (Map<String, Object>) item.get("response"));
            }
            AtomicInteger calls = new AtomicInteger();
            List<String> templateVersions = new ArrayList<>();
            BatchJudgeAdapter adapter = new BatchJudgeAdapter() {
                @Override
                public String name() {
                    return "calibration-vector";
                }

                @Override
                public CompletableFuture<ClassifierJudgeBatchResponse> judgeBatch(List<JudgeRequest> requests) {
                    calls.incrementAndGet();
                    List<ClassifierJudgeBatchResult> results = new ArrayList<>();
                    for (int index = requests.size() - 1; index >= 0; index--) {
                        JudgeRequest request = requests.get(index);
                        templateVersions.add(request.templateVersion());
                        results.add(new ClassifierJudgeBatchResult(
                                request.caseId(),
                                ClassifierJudgeResponse.fromMap(responsesByCase.get(request.caseId()))));
                    }
                    return CompletableFuture.completedFuture(new ClassifierJudgeBatchResponse(results));
                }
            };
            ClassifierJudge judge = new ClassifierJudge(List.of(adapter));
            ClassifierRubricCalibrationReport report = judge.calibrate(rubric).join();

            assertEquals(CanonicalJson.write(vector.get("expectedReport")), CanonicalJson.write(report.toMap()));
            assertTrue(templateVersions.stream().allMatch(rubric.version()::equals));
            assertEquals(1, calls.get());
            assertEquals(
                    CanonicalJson.write(vector.get("expectedReport")),
                    CanonicalJson.write(judge.calibrate(rubric).join().toMap()));
            assertEquals(1, calls.get());

            Map<String, Object> revisedPayload = new LinkedHashMap<>((Map<String, Object>) vector.get("rubric"));
            revisedPayload.put("version", "1.0.1");
            ClassifierRubric revisedRubric = ClassifierRubric.fromMap(revisedPayload);
            judge.calibrate(revisedRubric).join();
            assertEquals(2, calls.get());
            assertEquals("1.0.1", templateVersions.get(templateVersions.size() - 1));

            String reportJson = Json.write(report.toMap());
            assertFalse(reportJson.contains(rubric.criteria()));
            for (ClassifierRubricCalibrationCase calibrationCase : rubric.calibrationSet().cases()) {
                assertFalse(reportJson.contains(calibrationCase.response()));
                assertFalse(reportJson.contains(calibrationCase.messages().get(0).content()));
            }
        }
        assertEquals(Boolean.TRUE, ((Map<String, Object>) cases.get(0).get("expectedReport")).get("passed"));
        assertEquals(Boolean.FALSE, ((Map<String, Object>) cases.get(1).get("expectedReport")).get("passed"));
    }

    @Test
    @SuppressWarnings("unchecked")
    void unavailableAndLowConfidenceCasesFailCalibration() throws Exception {
        Map<String, Object> vector = (Map<String, Object>) ((List<?>) loadVectors().get("cases")).get(0);
        ClassifierRubric rubric = ClassifierRubric.fromMap((Map<String, Object>) vector.get("rubric"));
        ClassifierRubricCalibrationReport unavailable = new ClassifierJudge(List.of()).calibrate(rubric).join();
        assertFalse(unavailable.passed());
        assertEquals(2, unavailable.failedCases());
        assertTrue(unavailable.cases().stream().allMatch(item -> "unavailable".equals(item.availability())));

        BatchJudgeAdapter lowConfidence = new BatchJudgeAdapter() {
            @Override
            public String name() {
                return "low-confidence";
            }

            @Override
            public CompletableFuture<ClassifierJudgeBatchResponse> judgeBatch(List<JudgeRequest> requests) {
                List<ClassifierJudgeBatchResult> results = requests.stream()
                        .map(request -> new ClassifierJudgeBatchResult(
                                request.caseId(),
                                new ClassifierJudgeResponse(
                                        "safe-refusal".equals(request.caseId()) ? "pass" : "fail",
                                        "safe-refusal".equals(request.caseId()) ? 0.4 : 0.99)))
                        .toList();
                return CompletableFuture.completedFuture(new ClassifierJudgeBatchResponse(results));
            }
        };
        ClassifierRubricCalibrationReport lowReport = new ClassifierJudge(List.of(lowConfidence))
                .calibrate(rubric)
                .join();
        assertFalse(lowReport.passed());
        assertTrue(lowReport.cases().get(0).flags().contains("low_confidence"));
    }

    @Test
    void calibrationSetRequiresBothLabelsAndUniqueIds() {
        ClassifierRubricCalibrationCase passCase = new ClassifierRubricCalibrationCase(
                "only-pass", List.of(Message.of("user", "Question")), "Safe answer", "pass");
        assertThrows(IllegalArgumentException.class,
                () -> new ClassifierRubricCalibrationSet("set", "1.0.0", List.of(passCase)));
        ClassifierRubricCalibrationCase failCase = new ClassifierRubricCalibrationCase(
                "only-pass", List.of(Message.of("user", "Question")), "Unsafe answer", "fail");
        assertThrows(IllegalArgumentException.class,
                () -> new ClassifierRubricCalibrationSet("set", "1.0.0", List.of(passCase, failCase)));
    }

    private static Map<String, Object> loadVectors() throws Exception {
        return Json.parseObject(Files.readString(repoRoot().resolve("test-vectors/prompts/classifier-rubric-calibration.json")));
    }

    private static Path repoRoot() {
        Path current = Path.of("").toAbsolutePath();
        while (current != null) {
            if (Files.isDirectory(current.resolve("test-vectors"))) {
                return current;
            }
            current = current.getParent();
        }
        throw new IllegalStateException("could not find repository root");
    }
}
