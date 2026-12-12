package io.gavio.testing;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import io.gavio.interceptors.audit.AuditChain;
import io.gavio.interceptors.audit.AuditInterceptor;
import io.gavio.interceptors.audit.AuditRecord;
import io.gavio.interceptors.audit.AuditSink;
import io.gavio.prompts.ClassifierJudge;
import io.gavio.prompts.ClassifierJudgeConfig;
import io.gavio.prompts.ClassifierJudgeResponse;
import io.gavio.prompts.InMemoryClassifierJudgeCache;
import io.gavio.prompts.JudgeAdapter;
import io.gavio.prompts.JudgeRequest;
import io.gavio.types.Message;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;

class ClassifierJudgeAuditTest {

    @Test
    void keepsThePreEval13HashWhenClassifierMetadataIsAbsent() {
        AuditRecord record = AuditRecord.builder()
                .traceId("legacy").provider("test").model("fixture")
                .timestampUtc("2026-01-01T00:00:00+00:00").build();

        assertFalse(record.toMap().containsKey("classifier_judge"));
        assertEquals("db26562655bd7d8b241f0a87ddeaa223de108309cffcd265a53000ed000ede1f", record.contentHash());
    }

    @Test
    void recordsMetadataOnlyChainedVerdictsIncludingCacheHits() {
        CollectingSink sink = new CollectingSink();
        AuditInterceptor audit = new AuditInterceptor(sink, true);
        AtomicInteger calls = new AtomicInteger();
        JudgeAdapter adapter = adapter(calls);
        ClassifierJudge judge = new ClassifierJudge(
                List.of(adapter), new InMemoryClassifierJudgeCache(), audit);
        JudgeRequest request = request();
        ClassifierJudgeConfig config = config();

        judge.evaluate(request, config).join();
        judge.evaluate(request, config).join();

        assertEquals(1, calls.get());
        assertEquals(2, sink.records.size());
        assertTrue(AuditChain.verifyChain(sink.records));
        assertEquals("rubric-id", sink.records.get(0).classifierJudge().get("rubricId"));
        String serialized = sink.records.stream().map(AuditRecord::toJson).toList().toString();
        assertFalse(serialized.contains("private prompt text"));
        assertFalse(serialized.contains("private criteria text"));
        assertFalse(serialized.contains("private generated answer"));

        @SuppressWarnings("unchecked")
        Map<String, Object> verdict = (Map<String, Object>) sink.records.get(0).classifierJudge().get("result");
        verdict.put("label", "fail");
        assertFalse(AuditChain.verifyChain(sink.records));
    }

    @Test
    void requiresHashChainingAndPropagatesAuditStorageFailures() {
        AuditInterceptor unchained = new AuditInterceptor(new CollectingSink(), false);
        ClassifierJudge judge = new ClassifierJudge(List.of(adapter(new AtomicInteger())),
                new InMemoryClassifierJudgeCache(), unchained);
        assertThrows(CompletionException.class, () -> judge.evaluate(request(), config()).join());

        AuditSink failingSink = record -> CompletableFuture.failedFuture(new IllegalStateException("audit unavailable"));
        AuditInterceptor failing = new AuditInterceptor(failingSink, true);
        ClassifierJudge failingJudge = new ClassifierJudge(List.of(adapter(new AtomicInteger())),
                new InMemoryClassifierJudgeCache(), failing);
        CompletionException failure = assertThrows(
                CompletionException.class, () -> failingJudge.evaluate(request(), config()).join());
        assertTrue(failure.getMessage().contains("audit unavailable"));
    }

    private static JudgeRequest request() {
        return new JudgeRequest(
                "case-1", "refund.reply", "1.2.0",
                List.of(Message.of("user", "private prompt text")),
                "private criteria text", "private generated answer");
    }

    private static ClassifierJudgeConfig config() {
        return new ClassifierJudgeConfig("private criteria text", 0.8, "fail", "fail", "fail", "1.2.0", "rubric-id");
    }

    private static JudgeAdapter adapter(AtomicInteger calls) {
        return new JudgeAdapter() {
            @Override
            public String name() {
                return "fixture-classifier";
            }

            @Override
            public CompletableFuture<ClassifierJudgeResponse> judge(JudgeRequest ignored) {
                calls.incrementAndGet();
                return CompletableFuture.completedFuture(new ClassifierJudgeResponse("pass", 0.97));
            }
        };
    }

    private static final class CollectingSink implements AuditSink {
        private final List<AuditRecord> records = new ArrayList<>();

        @Override
        public CompletableFuture<Void> write(AuditRecord record) {
            records.add(record);
            return CompletableFuture.completedFuture(null);
        }
    }
}
