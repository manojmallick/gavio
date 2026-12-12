package io.gavio.prompts;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;

import io.gavio.json.Json;
import io.gavio.types.Message;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;

class ClassifierJudgeCacheTest {

    @Test
    @SuppressWarnings("unchecked")
    void sharedVectorUsesOpaqueHashAndStoresOnlyMetadata() throws Exception {
        Map<String, Object> vector = Json.parseObject(
                Files.readString(repoRoot().resolve("test-vectors/prompts/classifier-judge-cache-key.json")));
        Map<String, Object> input = (Map<String, Object>) vector.get("input");
        List<Message> messages = List.of(
                Message.of("system", "Reply clearly."),
                Message.of("user", "Question about refund."));
        ClassifierJudgeConfig config = new ClassifierJudgeConfig(
                "State the refund timeline accurately.", 0.8, "fail", "fail", "fail", "support-answer-v1");
        JudgeRequest request = new JudgeRequest(
                (String) input.get("caseId"),
                "support.reply",
                "2026-07-12",
                messages,
                "State the refund timeline accurately.",
                "The refund should arrive within five business days.");
        RecordingCache cache = new RecordingCache();
        JudgeAdapter adapter = new JudgeAdapter() {
            @Override
            public String name() {
                return "test-primary";
            }

            @Override
            public CompletableFuture<ClassifierJudgeResponse> judge(JudgeRequest ignored) {
                return CompletableFuture.completedFuture(new ClassifierJudgeResponse("pass", 0.95));
            }
        };

        new ClassifierJudge(List.of(adapter), cache).evaluate(request, config).join();

        assertEquals(vector.get("expectedCacheKey"), cache.readKeys.get(0));
        assertEquals(List.of(vector.get("expectedCacheKey")), cache.writeKeys);
        String metadata = Json.write(cache.values.values().stream().map(ClassifierJudgeResult::toMap).toList());
        assertFalse(metadata.contains(input.get("response").toString()));
        assertFalse(metadata.contains(input.get("criteria").toString()));
    }

    @Test
    void repeatedBatchUsesCacheMissesAndClearForcesFreshCalls() {
        List<List<String>> calls = new ArrayList<>();
        BatchJudgeAdapter adapter = new BatchJudgeAdapter() {
            @Override
            public String name() {
                return "cache-batch";
            }

            @Override
            public CompletableFuture<ClassifierJudgeBatchResponse> judgeBatch(List<JudgeRequest> requests) {
                calls.add(requests.stream().map(JudgeRequest::caseId).toList());
                List<ClassifierJudgeBatchResult> outcomes = requests.stream()
                        .map(request -> new ClassifierJudgeBatchResult(
                                request.caseId(), new ClassifierJudgeResponse("pass", 0.95)))
                        .toList();
                return CompletableFuture.completedFuture(new ClassifierJudgeBatchResponse(outcomes));
            }
        };
        InMemoryClassifierJudgeCache cache = new InMemoryClassifierJudgeCache();
        ClassifierJudge judge = new ClassifierJudge(List.of(adapter), cache);
        JudgeRequest caseA = request("case-a", "answer for case-a");
        JudgeRequest caseB = request("case-b", "answer for case-b");

        judge.evaluateBatch(List.of(caseA, caseB), List.of(config(), config())).join();
        judge.evaluateBatch(
                        List.of(caseA, request("case-b", "changed answer")),
                        List.of(config(), config()))
                .join();
        assertEquals(List.of(List.of("case-a", "case-b"), List.of("case-b")), calls);

        judge.evaluateBatch(List.of(caseA, caseB), List.of(config(), config())).join();
        assertEquals(2, calls.size());
        judge.clearCache();
        judge.evaluateBatch(List.of(caseA, caseB), List.of(config(), config())).join();
        assertEquals(3, calls.size());
    }

    @Test
    void rubricRevisionInvalidatesCacheAndUnavailableResultsAreNotCached() {
        AtomicInteger calls = new AtomicInteger();
        JudgeAdapter adapter = new JudgeAdapter() {
            @Override
            public String name() {
                return "single";
            }

            @Override
            public CompletableFuture<ClassifierJudgeResponse> judge(JudgeRequest ignored) {
                calls.incrementAndGet();
                return CompletableFuture.completedFuture(new ClassifierJudgeResponse("pass", 0.95));
            }
        };
        ClassifierJudge judge = new ClassifierJudge(List.of(adapter));
        JudgeRequest request = request("case-a", "answer for case-a");
        judge.evaluate(request, new ClassifierJudgeConfig("fixture criteria", 0.8, "fail", "fail", "fail", "rubric-v1"))
                .join();
        judge.evaluate(request, new ClassifierJudgeConfig("fixture criteria", 0.8, "fail", "fail", "fail", "rubric-v2"))
                .join();
        assertEquals(2, calls.get());

        AtomicInteger unavailableCalls = new AtomicInteger();
        InMemoryClassifierJudgeCache cache = new InMemoryClassifierJudgeCache();
        JudgeAdapter unavailable = new JudgeAdapter() {
            @Override
            public String name() {
                return "unavailable";
            }

            @Override
            public CompletableFuture<ClassifierJudgeResponse> judge(JudgeRequest ignored) {
                unavailableCalls.incrementAndGet();
                return CompletableFuture.failedFuture(new JudgeUnavailableException("backend unavailable"));
            }
        };
        ClassifierJudge unavailableJudge = new ClassifierJudge(List.of(unavailable), cache);
        unavailableJudge.evaluate(request, config()).join();
        unavailableJudge.evaluate(request, config()).join();
        assertEquals(2, unavailableCalls.get());
        assertEquals(0, cache.size());
    }

    private static JudgeRequest request(String caseId, String response) {
        return new JudgeRequest(
                caseId,
                "support.reply",
                "2026-07-12",
                List.of(Message.of("user", "fixture prompt")),
                "fixture criteria",
                response);
    }

    private static ClassifierJudgeConfig config() {
        return new ClassifierJudgeConfig("fixture criteria");
    }

    private static final class RecordingCache implements ClassifierJudgeCache {
        private final List<String> readKeys = new ArrayList<>();
        private final List<String> writeKeys = new ArrayList<>();
        private final Map<String, ClassifierJudgeResult> values = new HashMap<>();

        @Override
        public Optional<ClassifierJudgeResult> get(String key) {
            readKeys.add(key);
            return Optional.ofNullable(values.get(key));
        }

        @Override
        public void put(String key, ClassifierJudgeResult result) {
            writeKeys.add(key);
            values.put(key, result);
        }

        @Override
        public void clear() {
            values.clear();
        }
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
