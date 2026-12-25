import io.gavio.Gateway;
import io.gavio.GavioException.LoopGuardException;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.interceptors.reliability.LoopGuard;
import io.gavio.interceptors.reliability.LoopGuardPolicy;
import io.gavio.interceptors.reliability.LoopGuardStore;
import io.gavio.providers.MockProvider;
import io.gavio.providers.ProviderAdapter;
import io.gavio.types.Provider;
import io.gavio.types.ToolCall;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;

/** Offline loop-progress demonstration with caller-declared synthetic signals. */
public final class LoopProgressDemo {
    private static final class PollingProvider implements ProviderAdapter {
        private final MockProvider delegate = new MockProvider("status checked");
        private int dispatches;

        @Override
        public String providerName() {
            return "mock";
        }

        @Override
        public CompletableFuture<GavioResponse> complete(GavioRequest request) {
            dispatches++;
            return delegate.complete(request).thenApply(response -> response.withToolCalls(List.of(
                    new ToolCall("poll-1", "check_status", Map.of("job", "synthetic-job")))));
        }

        @Override
        public CompletableFuture<Boolean> healthCheck() {
            return CompletableFuture.completedFuture(true);
        }
    }

    private static GavioRequest.Builder request(String runId, int counter, String priorAttemptRef) {
        return GavioRequest.builder()
                .message("user", "check the synthetic job status")
                .model("mock")
                .provider(Provider.MOCK)
                .metadata("runId", runId)
                .metadata("loopGuardProgressCounter", counter)
                .metadata("loopGuardPriorAttemptRef", priorAttemptRef);
    }

    public static void main(String[] args) {
        PollingProvider provider = new PollingProvider();
        LoopGuardStore store = new LoopGuardStore();
        Gateway gateway = Gateway.builder()
                .adapter(provider)
                .model("mock")
                .use(LoopGuard.builder(LoopGuardPolicy.builder("loop-progress-demo")
                        .maxSteps(12)
                        .maxRepeatedToolCalls(3)
                        .build()).store(store).build())
                .build();

        for (int counter = 0; counter < 5; counter++) {
            gateway.complete(request("progress-demo", counter, "progress-attempt-" + (counter - 1)).build()).join();
        }
        System.out.println("Progressing repeated polls admitted: 5 of 5, dispatches " + provider.dispatches);

        for (int attempt = 0; attempt < 3; attempt++) {
            gateway.complete(request("stalled-demo", 0, "stalled-attempt-" + (attempt - 1)).build()).join();
        }
        try {
            gateway.complete(request("stalled-demo", 0, "stalled-attempt-2").build()).join();
            throw new AssertionError("the stalled repeated action was not stopped");
        } catch (CompletionException failure) {
            if (!(failure.getCause() instanceof LoopGuardException stopped)) {
                throw failure;
            }
            System.out.println("Stalled repeat blocked before attempt 4: blocked="
                    + stopped.decision().get("blocked") + ", reason="
                    + stopped.decision().get("reason") + ", prior="
                    + stopped.decision().get("priorAttemptRef"));
        }

        gateway.complete(request("stalled-demo", 1, "stalled-attempt-3-after-state-change").build()).join();
        System.out.println("Recovery after a declared state change admitted, dispatches " + provider.dispatches);
        System.out.println("The progress counter is caller-declared and is not independently verified");
        if (provider.dispatches != 9) {
            throw new AssertionError("unexpected provider dispatch count " + provider.dispatches);
        }
    }
}
