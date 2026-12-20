package io.gavio.interceptors.audit;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.assertThrows;

import io.gavio.GavioException.ResidencyPolicyBlockedException;
import io.gavio.GavioRequest;
import io.gavio.Gateway;
import io.gavio.GavioResponse;
import io.gavio.providers.ProviderAdapter;
import io.gavio.interceptors.audit.sinks.StdoutSink;
import io.gavio.types.TokenUsage;
import java.io.ByteArrayOutputStream;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;

class AuditTest {

    @Test
    void residencyDenialNeverCallsAdapterAndAppearsInAuditMetadata() {
        AtomicInteger calls = new AtomicInteger();
        ProviderAdapter adapter = new ProviderAdapter() {
            @Override
            public String providerName() {
                return "mock";
            }

            @Override
            public CompletableFuture<GavioResponse> complete(GavioRequest request) {
                calls.incrementAndGet();
                return CompletableFuture.completedFuture(GavioResponse.builder()
                        .traceId(request.traceId()).model(request.model()).provider("mock").content("ok").build());
            }

            @Override
            public CompletableFuture<Boolean> healthCheck() {
                return CompletableFuture.completedFuture(true);
            }
        };
        List<AuditRecord> records = new ArrayList<>();
        AuditSink sink = record -> {
            records.add(record);
            return CompletableFuture.completedFuture(null);
        };
        Gateway gateway = Gateway.builder().adapter(adapter).use(new AuditInterceptor(sink)).build();
        GavioRequest request = GavioRequest.builder().message("user", "secret prompt").residency("eu").build();

        CompletionException failure = assertThrows(CompletionException.class, () -> gateway.complete(request).join());

        assertTrue(failure.getCause() instanceof ResidencyPolicyBlockedException);
        assertEquals(0, calls.get());
        assertEquals("blocked", records.get(0).status());
        assertEquals("deny", records.get(0).dataResidency().get(0).get("outcome"));
        assertFalse(records.get(0).toJson().contains("secret prompt"));
    }

    @Test
    void dryRunAuditsWouldBlockWithoutCallingAdapter() {
        AtomicInteger calls = new AtomicInteger();
        ProviderAdapter adapter = new ProviderAdapter() {
            @Override
            public String providerName() {
                return "mock";
            }

            @Override
            public CompletableFuture<GavioResponse> complete(GavioRequest request) {
                calls.incrementAndGet();
                return CompletableFuture.completedFuture(GavioResponse.builder()
                        .traceId(request.traceId()).model(request.model()).provider("mock").content("ok").build());
            }

            @Override
            public CompletableFuture<Boolean> healthCheck() {
                return CompletableFuture.completedFuture(true);
            }
        };
        List<AuditRecord> records = new ArrayList<>();
        AuditSink sink = record -> {
            records.add(record);
            return CompletableFuture.completedFuture(null);
        };
        Gateway gateway = Gateway.builder().adapter(adapter).dryRun(true).use(new AuditInterceptor(sink)).build();
        GavioRequest request = GavioRequest.builder().message("user", "secret prompt").residency("eu").build();

        assertThrows(CompletionException.class, () -> gateway.complete(request).join());

        assertEquals(0, calls.get());
        assertEquals("would_block", records.get(0).dataResidency().get(0).get("outcome"));
    }

    @Test
    void recordSerialisesWithoutContent() {
        AuditRecord rec = AuditRecord.builder()
                .traceId("t-1").provider("mock").model("mock")
                .promptHash(AuditRecord.hashText("hello"))
                .tokenUsage(new TokenUsage(10, 5))
                .build();
        assertEquals(15, rec.tokenUsage().totalTokens());
        assertEquals("1.0", rec.schemaVersion());
        assertFalse(rec.toJson().contains("hello")); // only the hash, never the text
    }

    @Test
    void hashesAre64HexChars() {
        String h = AuditRecord.hashText("anything");
        assertEquals(64, h.length());
        assertTrue(h.matches("[0-9a-f]{64}"));
    }

    @Test
    void stdoutSinkWritesLine() {
        ByteArrayOutputStream buf = new ByteArrayOutputStream();
        StdoutSink sink = new StdoutSink(true, new PrintStream(buf, true, StandardCharsets.UTF_8));
        AuditRecord rec = AuditRecord.builder()
                .traceId("trace-abc").provider("mock").model("mock").build();
        sink.write(rec).join();
        String out = buf.toString(StandardCharsets.UTF_8);
        assertTrue(out.contains("gavio:audit"));
        assertTrue(out.contains("mock/mock"));
    }

    @Test
    void contentHashIsStable() {
        AuditRecord rec = AuditRecord.builder()
                .traceId("t").provider("mock").model("mock").timestampUtc("2026-07-01T00:00:00Z")
                .build();
        assertEquals(rec.contentHash(), rec.contentHash());
        assertEquals(64, rec.contentHash().length());
    }
}
