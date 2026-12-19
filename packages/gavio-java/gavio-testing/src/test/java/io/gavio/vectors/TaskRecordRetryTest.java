package io.gavio.vectors;

import static org.junit.jupiter.api.Assertions.assertEquals;

import io.gavio.Gateway;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.interceptors.audit.AuditInterceptor;
import io.gavio.interceptors.audit.AuditRecord;
import io.gavio.interceptors.audit.AuditSink;
import io.gavio.interceptors.reliability.RetryInterceptor;
import io.gavio.providers.MockProvider;
import io.gavio.providers.ProviderAdapter;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;

/** Ensures retries from the executor policy reach persisted task audit data. */
class TaskRecordRetryTest {

    private static final class Collector implements AuditSink {
        final List<AuditRecord> records = new ArrayList<>();

        @Override
        public CompletableFuture<Void> write(AuditRecord record) {
            records.add(record);
            return CompletableFuture.completedFuture(null);
        }
    }

    private static final class FlakyProvider implements ProviderAdapter {
        private final AtomicInteger attempts = new AtomicInteger();
        private final MockProvider mock = new MockProvider("done");

        @Override
        public String providerName() { return "mock"; }

        @Override
        public CompletableFuture<GavioResponse> complete(GavioRequest request) {
            if (attempts.incrementAndGet() == 1) {
                return CompletableFuture.failedFuture(new IllegalStateException("transient"));
            }
            return mock.complete(request);
        }

        @Override
        public CompletableFuture<Boolean> healthCheck() {
            return CompletableFuture.completedFuture(true);
        }
    }

    @Test
    void retryPolicyCountIsPersisted() {
        Collector sink = new Collector();
        Gateway gateway = Gateway.builder().adapter(new FlakyProvider()).model("mock")
                .use(new AuditInterceptor(sink))
                .use(RetryInterceptor.builder().maxAttempts(2).baseDelayMs(0).jitter(false)
                        .retryOn(List.of(IllegalStateException.class)).build())
                .build();
        gateway.complete(GavioRequest.builder().message("user", "retry me").model("mock")
                .metadata("runId", "retry-task").build()).join();
        assertEquals(1, sink.records.size());
        assertEquals(1, sink.records.get(0).retryCount());
        assertEquals("retry-task", sink.records.get(0).rootRunId());
        assertEquals("ok", sink.records.get(0).status());
    }
}
