package io.gavio.interceptors.pii;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertTrue;

import io.gavio.Gateway;
import io.gavio.GavioException.PiiBlockedException;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.interceptors.Interceptor;
import io.gavio.interceptors.InterceptorContext;
import io.gavio.interceptors.StreamDecision;
import io.gavio.interceptors.StreamJudgeContext;
import io.gavio.interceptors.StreamingInterceptor;
import io.gavio.inspector.InspectorConfig;
import io.gavio.json.Json;
import io.gavio.providers.MockProvider;
import io.gavio.providers.ProviderAdapter;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Flow;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;

class PiiStreamJudgeTest {

    private static final class ScriptedAdapter implements ProviderAdapter {
        private final List<String> chunks;
        private final MockProvider responseBuilder = new MockProvider();
        private int consumedChunks;

        private ScriptedAdapter(List<String> chunks) {
            this.chunks = chunks;
        }

        @Override
        public String providerName() {
            return "mock";
        }

        @Override
        public CompletableFuture<GavioResponse> complete(GavioRequest request) {
            return responseBuilder.complete(request);
        }

        @Override
        public Flow.Publisher<String> stream(GavioRequest request) {
            return subscriber -> subscriber.onSubscribe(new Flow.Subscription() {
                private int index;
                private boolean cancelled;

                @Override
                public void request(long amount) {
                    for (long sent = 0; sent < amount && index < chunks.size() && !cancelled; sent++) {
                        consumedChunks++;
                        subscriber.onNext(chunks.get(index++));
                    }
                    if (index >= chunks.size() && !cancelled) {
                        cancelled = true;
                        subscriber.onComplete();
                    }
                }

                @Override
                public void cancel() {
                    cancelled = true;
                }
            });
        }

        @Override
        public GavioResponse buildStreamResponse(GavioRequest request, String content, long startedNanos) {
            return responseBuilder.buildStreamResponse(request, content, startedNanos);
        }

        @Override
        public CompletableFuture<Boolean> healthCheck() {
            return CompletableFuture.completedFuture(true);
        }

        int consumedChunks() {
            return consumedChunks;
        }
    }

    private static final class UnsafeStreamingInterceptor implements StreamingInterceptor {
        private final AtomicInteger calls = new AtomicInteger();

        @Override
        public String name() {
            return "unsafe-stream-hook";
        }

        @Override
        public boolean dryRunSafe() {
            return false;
        }

        @Override
        public CompletableFuture<StreamDecision> onStreamChunk(
                String chunk, StreamJudgeContext stream, InterceptorContext ctx) {
            calls.incrementAndGet();
            return CompletableFuture.completedFuture(StreamDecision.pass(chunk));
        }
    }

    private static final class IbanInjector implements Interceptor {
        @Override
        public String name() {
            return "inject-iban";
        }

        @Override
        public CompletableFuture<GavioResponse> after(GavioResponse response, InterceptorContext ctx) {
            return CompletableFuture.completedFuture(
                    response.withContent(response.content() + " GB82 WEST 1234 5698 7654 32"));
        }
    }

    private static Path vectorFile() {
        Path dir = Path.of("").toAbsolutePath();
        while (dir != null) {
            Path candidate = dir.resolve("test-vectors/stream-judge/iban-hard-stop.json");
            if (Files.isRegularFile(candidate)) {
                return candidate;
            }
            dir = dir.getParent();
        }
        throw new IllegalStateException("could not locate stream judge vector from working directory");
    }

    @SuppressWarnings("unchecked")
    @Test
    void stopsProviderAtSplitIbanAndEmitsOnlySafePrefix() throws IOException, InterruptedException {
        Map<String, Object> vector = Json.parseObject(Files.readString(vectorFile()));
        List<String> chunks = ((List<Object>) vector.get("chunks")).stream().map(Object::toString).toList();
        ScriptedAdapter adapter = new ScriptedAdapter(chunks);
        Gateway gateway = Gateway.builder()
                .adapter(adapter)
                .inspect(InspectorConfig.builder().enabled(true).startServer(false).build())
                .use(new PiiStreamJudge())
                .build();

        StringBuilder output = new StringBuilder();
        AtomicReference<Throwable> failure = new AtomicReference<>();
        CountDownLatch completed = new CountDownLatch(1);
        gateway.stream(GavioRequest.builder().message("user", "check output").model("mock").build())
                .subscribe(new Flow.Subscriber<>() {
                    @Override
                    public void onSubscribe(Flow.Subscription subscription) {
                        subscription.request(1);
                    }

                    @Override
                    public void onNext(String item) {
                        output.append(item);
                    }

                    @Override
                    public void onError(Throwable error) {
                        failure.set(error);
                        completed.countDown();
                    }

                    @Override
                    public void onComplete() {
                        completed.countDown();
                    }
                });

        assertTrue(completed.await(5, TimeUnit.SECONDS), "stream did not terminate");
        assertEquals(vector.get("expectedSafePrefix"), output.toString());
        assertTrue(!output.toString().contains("GB82"));
        assertEquals(((Number) vector.get("consumedChunks")).intValue(), adapter.consumedChunks());
        PiiBlockedException blocked = assertInstanceOf(PiiBlockedException.class, failure.get());
        assertTrue(blocked.entityTypes().contains(vector.get("blockedEntityType").toString()));
        Map<String, Object> summary = gateway.inspector().buffer().summaries(10).get(0);
        assertEquals("blocked", summary.get("status"));
        Map<String, Object> trace = gateway.inspector().buffer().trace(summary.get("traceId").toString());
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> events = (List<Map<String, Object>>) trace.get("events");
        Map<String, Object> judgeEvent = events.stream()
                .filter(event -> "interceptor.after.end".equals(event.get("type")))
                .filter(event -> {
                    Map<?, ?> data = (Map<?, ?>) event.get("data");
                    return "pii_stream_judge".equals(data.get("name"));
                })
                .findFirst()
                .orElseThrow();
        assertTrue(((Map<?, ?>) ((Map<?, ?>) judgeEvent.get("data")).get("decision"))
                .containsKey("pii_stream_judge"));
    }

    @Test
    void skipsStreamingInterceptorsMarkedUnsafeForDryRun() throws InterruptedException {
        ScriptedAdapter adapter = new ScriptedAdapter(List.of("safe text"));
        UnsafeStreamingInterceptor unsafe = new UnsafeStreamingInterceptor();
        Gateway gateway = Gateway.builder().adapter(adapter).dryRun(true).use(unsafe).build();
        StringBuilder output = new StringBuilder();
        AtomicReference<Throwable> failure = new AtomicReference<>();
        CountDownLatch completed = new CountDownLatch(1);
        gateway.stream(GavioRequest.builder().message("user", "check").model("mock").build())
                .subscribe(new Flow.Subscriber<>() {
                    @Override
                    public void onSubscribe(Flow.Subscription subscription) {
                        subscription.request(1);
                    }

                    @Override
                    public void onNext(String item) {
                        output.append(item);
                    }

                    @Override
                    public void onError(Throwable error) {
                        failure.set(error);
                        completed.countDown();
                    }

                    @Override
                    public void onComplete() {
                        completed.countDown();
                    }
                });
        assertTrue(completed.await(5, TimeUnit.SECONDS), "stream did not terminate");
        assertEquals("safe text", output.toString());
        assertTrue(failure.get() == null);
        assertEquals(0, unsafe.calls.get());
    }

    @Test
    void rechecksFinalPostInterceptorOutputBeforeEmittingAnything() throws InterruptedException {
        ScriptedAdapter adapter = new ScriptedAdapter(List.of("safe provider output"));
        Gateway gateway = Gateway.builder().adapter(adapter).use(new PiiStreamJudge()).use(new IbanInjector()).build();
        StringBuilder output = new StringBuilder();
        AtomicReference<Throwable> failure = new AtomicReference<>();
        CountDownLatch completed = new CountDownLatch(1);

        gateway.stream(GavioRequest.builder().message("user", "check output").model("mock").build())
                .subscribe(new Flow.Subscriber<>() {
                    @Override
                    public void onSubscribe(Flow.Subscription subscription) {
                        subscription.request(1);
                    }

                    @Override
                    public void onNext(String item) {
                        output.append(item);
                    }

                    @Override
                    public void onError(Throwable error) {
                        failure.set(error);
                        completed.countDown();
                    }

                    @Override
                    public void onComplete() {
                        completed.countDown();
                    }
                });

        assertTrue(completed.await(5, TimeUnit.SECONDS), "stream did not terminate");
        assertEquals("", output.toString());
        assertInstanceOf(PiiBlockedException.class, failure.get());
    }
}
