package io.gavio.prompts;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import io.gavio.json.Json;
import io.gavio.types.Message;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.stream.Collectors;
import org.junit.jupiter.api.Test;

class ClassifierJudgeBatchTest {

    @Test
    @SuppressWarnings("unchecked")
    void sharedBatchVectorMapsOutOfOrderResultsWithOneCall() throws Exception {
        Map<String, Object> vector = loadBatchVector();
        Map<String, Object> rawResponse = (Map<String, Object>) vector.get("response");
        ClassifierJudgeBatchResponse response = ClassifierJudgeBatchResponse.fromMap(rawResponse);
        assertEquals(Json.write(rawResponse), Json.write(response.toMap()));

        AtomicInteger calls = new AtomicInteger();
        List<String> seen = new ArrayList<>();
        BatchJudgeAdapter adapter = new BatchJudgeAdapter() {
            @Override
            public String name() {
                return "batch";
            }

            @Override
            public CompletableFuture<ClassifierJudgeBatchResponse> judgeBatch(List<JudgeRequest> requests) {
                calls.incrementAndGet();
                seen.addAll(requests.stream().map(JudgeRequest::caseId).toList());
                return CompletableFuture.completedFuture(response);
            }
        };
        List<String> requestIds = (List<String>) vector.get("requestCaseIds");
        List<ClassifierJudgeResult> results = new ClassifierJudge(List.of(adapter)).evaluateBatch(
                        List.of(request(requestIds.get(0)), request(requestIds.get(1))),
                        List.of(config(), config()))
                .join();

        assertEquals(1, calls.get());
        assertEquals(requestIds, seen);
        assertEquals(List.of("pass", "fail"), results.stream().map(ClassifierJudgeResult::label).toList());
        assertEquals(List.of(true, false), results.stream().map(ClassifierJudgeResult::passed).toList());
    }

    @Test
    void malformedBatchMappingFallsBackPerCase() {
        AtomicInteger fallbackCalls = new AtomicInteger();
        BatchJudgeAdapter malformed = new BatchJudgeAdapter() {
            @Override
            public String name() {
                return "batch";
            }

            @Override
            public CompletableFuture<ClassifierJudgeBatchResponse> judgeBatch(List<JudgeRequest> requests) {
                return CompletableFuture.completedFuture(new ClassifierJudgeBatchResponse(List.of(
                        new ClassifierJudgeBatchResult("case-a", new ClassifierJudgeResponse("pass", 0.9)))));
            }
        };
        JudgeAdapter fallback = new JudgeAdapter() {
            @Override
            public String name() {
                return "fallback";
            }

            @Override
            public CompletableFuture<ClassifierJudgeResponse> judge(JudgeRequest request) {
                fallbackCalls.incrementAndGet();
                return CompletableFuture.completedFuture(new ClassifierJudgeResponse("pass", 0.95));
            }
        };

        List<ClassifierJudgeResult> results = new ClassifierJudge(List.of(malformed, fallback))
                .evaluateBatch(List.of(request("case-a"), request("case-b")), List.of(config(), config()))
                .join();

        assertEquals(2, fallbackCalls.get());
        assertEquals(List.of(2, 2), results.stream().map(ClassifierJudgeResult::attempts).toList());
        assertTrue(results.stream().allMatch(ClassifierJudgeResult::passed));
        assertTrue(results.stream().allMatch(result -> result.flags().contains("judge_unavailable")));
    }

    @Test
    void unavailableBatchAdapterUsesConfiguredFallback() {
        AtomicInteger fallbackCalls = new AtomicInteger();
        BatchJudgeAdapter unavailable = new BatchJudgeAdapter() {
            @Override
            public String name() {
                return "unavailable-batch";
            }

            @Override
            public CompletableFuture<ClassifierJudgeBatchResponse> judgeBatch(List<JudgeRequest> requests) {
                return CompletableFuture.failedFuture(new JudgeUnavailableException("backend unavailable"));
            }
        };
        JudgeAdapter fallback = new JudgeAdapter() {
            @Override
            public String name() {
                return "fallback";
            }

            @Override
            public CompletableFuture<ClassifierJudgeResponse> judge(JudgeRequest request) {
                fallbackCalls.incrementAndGet();
                return CompletableFuture.completedFuture(new ClassifierJudgeResponse("pass", 0.95));
            }
        };

        List<ClassifierJudgeResult> results = new ClassifierJudge(List.of(unavailable, fallback))
                .evaluateBatch(List.of(request("case-a"), request("case-b")), List.of(config(), config()))
                .join();

        assertEquals(2, fallbackCalls.get());
        assertTrue(results.stream().allMatch(ClassifierJudgeResult::passed));
        assertTrue(results.stream().allMatch(result -> result.flags().contains("judge_unavailable")));
    }

    @Test
    void lowConfidenceEscalatesOnlyThatCaseInTheNextBatch() {
        List<List<String>> primaryRequests = new ArrayList<>();
        List<List<String>> fallbackRequests = new ArrayList<>();
        BatchJudgeAdapter primary = new BatchJudgeAdapter() {
            @Override
            public String name() {
                return "primary-batch";
            }

            @Override
            public CompletableFuture<ClassifierJudgeBatchResponse> judgeBatch(List<JudgeRequest> requests) {
                primaryRequests.add(requests.stream().map(JudgeRequest::caseId).toList());
                return CompletableFuture.completedFuture(new ClassifierJudgeBatchResponse(List.of(
                        new ClassifierJudgeBatchResult("case-a", new ClassifierJudgeResponse("pass", 0.95)),
                        new ClassifierJudgeBatchResult("case-b", new ClassifierJudgeResponse("pass", 0.4)))));
            }
        };
        BatchJudgeAdapter fallback = new BatchJudgeAdapter() {
            @Override
            public String name() {
                return "fallback-batch";
            }

            @Override
            public CompletableFuture<ClassifierJudgeBatchResponse> judgeBatch(List<JudgeRequest> requests) {
                fallbackRequests.add(requests.stream().map(JudgeRequest::caseId).toList());
                return CompletableFuture.completedFuture(new ClassifierJudgeBatchResponse(List.of(
                        new ClassifierJudgeBatchResult("case-b", new ClassifierJudgeResponse("pass", 0.92)))));
            }
        };
        ClassifierJudgeConfig escalation = new ClassifierJudgeConfig(
                "fixture criteria", 0.8, "escalate", "fail", "fail");

        List<ClassifierJudgeResult> results = new ClassifierJudge(List.of(primary, fallback))
                .evaluateBatch(
                        List.of(request("case-a"), request("case-b")),
                        List.of(config(), escalation))
                .join();

        assertEquals(List.of(List.of("case-a", "case-b")), primaryRequests);
        assertEquals(List.of(List.of("case-b")), fallbackRequests);
        assertEquals(List.of(1, 2), results.stream().map(ClassifierJudgeResult::attempts).toList());
        assertTrue(results.get(1).escalated());
        assertEquals("escalate", results.get(1).action());
    }

    @Test
    @SuppressWarnings("unchecked")
    void evalSuiteCollectsCasesAndKeepsReportOrder() throws Exception {
        Map<String, Object> vector = Json.parseObject(
                Files.readString(repoRoot().resolve("test-vectors/prompts/registry-evals.json")));
        List<PromptTemplate> templates = ((List<Map<String, Object>>) vector.get("templates"))
                .stream().map(PromptTemplate::fromMap).toList();
        PromptRegistry registry = new PromptRegistry(templates);
        Map<String, Object> variables = Map.of("customerName", "Avery", "topic", "refund status");
        EvalCase caseA = new EvalCase(
                "case-a", "support.reply", "2026-07-12", variables, List.of(), Map.of(), null, config());
        EvalCase caseB = new EvalCase(
                "case-b", "support.reply", "2026-07-12", variables, List.of(), Map.of(), null, config());
        EvalSuite suite = new EvalSuite("batch-suite", List.of(caseA, caseB));
        AtomicInteger calls = new AtomicInteger();
        BatchJudgeAdapter adapter = new BatchJudgeAdapter() {
            @Override
            public String name() {
                return "batch";
            }

            @Override
            public CompletableFuture<ClassifierJudgeBatchResponse> judgeBatch(List<JudgeRequest> requests) {
                calls.incrementAndGet();
                List<ClassifierJudgeBatchResult> outcomes = requests.stream()
                        .map(request -> new ClassifierJudgeBatchResult(
                                request.caseId(), new ClassifierJudgeResponse("pass", 0.9)))
                        .collect(Collectors.toList());
                return CompletableFuture.completedFuture(new ClassifierJudgeBatchResponse(outcomes));
            }
        };

        ClassifierJudge judge = new ClassifierJudge(List.of(adapter));
        EvalReport report = suite.runAsync(
                        registry,
                        (_prompt, testCase) -> "answer for " + testCase.id(),
                        judge)
                .join();
        EvalReport rerun = suite.runAsync(
                        registry,
                        (_prompt, testCase) -> "answer for " + testCase.id(),
                        judge)
                .join();

        assertEquals(1, calls.get());
        assertEquals(List.of("case-a", "case-b"), report.cases().stream().map(EvalCaseResult::id).toList());
        assertTrue(report.cases().stream().allMatch(EvalCaseResult::passed));
        assertTrue(rerun.cases().stream().allMatch(EvalCaseResult::passed));
    }

    private static JudgeRequest request(String caseId) {
        return new JudgeRequest(
                caseId,
                "support.reply",
                "2026-07-12",
                List.of(Message.of("user", "fixture prompt")),
                "fixture criteria",
                "answer for " + caseId);
    }

    private static ClassifierJudgeConfig config() {
        return new ClassifierJudgeConfig("fixture criteria");
    }

    private static Map<String, Object> loadBatchVector() throws Exception {
        return Json.parseObject(Files.readString(repoRoot().resolve("test-vectors/prompts/classifier-judge-batch.json")));
    }

    private static Path repoRoot() {
        Path cwd = Path.of("").toAbsolutePath();
        for (Path path = cwd; path != null; path = path.getParent()) {
            if (Files.isDirectory(path.resolve("test-vectors"))) {
                return path;
            }
        }
        throw new AssertionError("repository root not found from " + cwd);
    }
}
