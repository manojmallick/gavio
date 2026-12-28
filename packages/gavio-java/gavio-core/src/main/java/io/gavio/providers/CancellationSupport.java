package io.gavio.providers;

import io.gavio.CancellationToken;
import io.gavio.GavioException.ProviderCancelledException;
import java.util.concurrent.CompletableFuture;

/** Shared best-effort cancellation wiring for provider HTTP futures. */
public final class CancellationSupport {

    private CancellationSupport() {}

    public static <T> CompletableFuture<T> bestEffortCancel(
            CompletableFuture<T> request, CancellationToken token) {
        if (token == null) return request;
        if (token.isCancelled()) {
            request.cancel(true);
            return CompletableFuture.failedFuture(new ProviderCancelledException(false));
        }

        CompletableFuture<T> result = new CompletableFuture<>();
        AutoCloseable registration = token.onCancel(() -> {
            if (!request.isDone() && result.completeExceptionally(new ProviderCancelledException(true))) {
                request.cancel(true);
            }
        });
        request.whenComplete((value, error) -> {
            try {
                registration.close();
            } catch (Exception ignored) {
                // Listener removal is best effort and does not change request outcome.
            }
            if (error == null) result.complete(value);
            else result.completeExceptionally(error);
        });
        return result;
    }
}
