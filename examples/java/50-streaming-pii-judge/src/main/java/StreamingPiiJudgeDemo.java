import io.gavio.Gateway;
import io.gavio.GavioException.PiiBlockedException;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.interceptors.pii.PiiStreamJudge;
import io.gavio.json.Json;
import io.gavio.providers.MockProvider;
import io.gavio.providers.ProviderAdapter;
import io.gavio.types.Provider;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Flow;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

/** Offline F-REL-10 example with a scripted provider stream. */
public final class StreamingPiiJudgeDemo {

    private static final List<String> CHUNKS = List.of(
            "Safe text before any sensitive data. This sentence is intentionally longer than the 64-character lookbehind buffer so the example can emit safe text before the breach. ",
            "The account is GB82 WEST 1234 5698",
            " 7654 32 and this chunk must never be consumed.",
            "A provider tail after the breach must never arrive.");

    private StreamingPiiJudgeDemo() {}

    public static void main(String[] args) throws InterruptedException {
        ScriptedAdapter adapter = new ScriptedAdapter();
        Gateway gateway = Gateway.builder().adapter(adapter).model("mock").use(new PiiStreamJudge()).build();
        StringBuilder safePrefix = new StringBuilder();
        AtomicReference<Throwable> failure = new AtomicReference<>();
        CountDownLatch completed = new CountDownLatch(1);

        gateway.stream(GavioRequest.builder()
                .model("mock")
                .provider(Provider.MOCK)
                .message("user", "Check the generated account details.")
                .build()).subscribe(new Flow.Subscriber<>() {
            @Override
            public void onSubscribe(Flow.Subscription subscription) {
                subscription.request(1);
            }

            @Override
            public void onNext(String item) {
                safePrefix.append(item);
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

        if (!completed.await(5, TimeUnit.SECONDS)) {
            throw new IllegalStateException("scripted stream did not terminate");
        }
        boolean blocked = failure.get() instanceof PiiBlockedException;
        System.out.println(Json.write(Map.of(
                "blocked", blocked,
                "safePrefix", safePrefix.toString(),
                "safePrefixContainsIban", safePrefix.toString().contains("GB82"),
                "providerChunksConsumed", adapter.consumedChunks,
                "providerChunksAvailable", CHUNKS.size(),
                "errorMessage", failure.get() == null ? "" : failure.get().getMessage())));
    }

    private static final class ScriptedAdapter implements ProviderAdapter {
        private final MockProvider responseBuilder = new MockProvider();
        private int consumedChunks;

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
                    for (long sent = 0; sent < amount && index < CHUNKS.size() && !cancelled; sent++) {
                        consumedChunks++;
                        subscriber.onNext(CHUNKS.get(index++));
                    }
                    if (index >= CHUNKS.size() && !cancelled) {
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
    }
}
