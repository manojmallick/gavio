import io.gavio.Gateway;
import io.gavio.GavioException.RateLimitException;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.interceptors.reliability.RetryInterceptor;
import io.gavio.json.Json;
import io.gavio.providers.MockProvider;
import io.gavio.providers.ProviderAdapter;
import io.gavio.types.Provider;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.atomic.AtomicInteger;

/** Offline example of honoring a provider 429 retry hint. */
public final class ProviderRateLimitFeedbackDemo {

    private static final long RETRY_AFTER_MS = 25;

    private ProviderRateLimitFeedbackDemo() {}

    public static void main(String[] args) {
        ScriptedAdapter adapter = new ScriptedAdapter();
        Gateway gateway = Gateway.builder()
                .model("mock")
                .adapter(adapter)
                .use(RetryInterceptor.builder()
                        .maxAttempts(2)
                        .jitter(false)
                        .maxProviderDelayMs(1_000)
                        .build())
                .build();
        GavioResponse response = gateway.complete(GavioRequest.builder()
                .model("mock")
                .provider(Provider.MOCK)
                .message("user", "Return a short success message.")
                .build()).join();
        if (adapter.providerCalls.get() != 2) {
            throw new IllegalStateException("provider retry feedback was not honored");
        }
        System.out.println(Json.write(Map.of(
                "providerCalls", adapter.providerCalls.get(),
                "retryAfterMs", RETRY_AFTER_MS,
                "content", response.content())));
    }

    private static final class ScriptedAdapter implements ProviderAdapter {
        private final AtomicInteger providerCalls = new AtomicInteger();
        private final MockProvider delegate = new MockProvider();

        @Override
        public String providerName() {
            return "mock";
        }

        @Override
        public CompletableFuture<GavioResponse> complete(GavioRequest request) {
            if (providerCalls.incrementAndGet() == 1) {
                return CompletableFuture.failedFuture(
                        new RateLimitException("scripted provider 429", 429, "rate-limit-demo", RETRY_AFTER_MS));
            }
            return delegate.complete(request);
        }

        @Override
        public CompletableFuture<Boolean> healthCheck() {
            return CompletableFuture.completedFuture(true);
        }
    }
}
