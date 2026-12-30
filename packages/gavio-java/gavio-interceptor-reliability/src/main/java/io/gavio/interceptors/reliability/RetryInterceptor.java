package io.gavio.interceptors.reliability;

import io.gavio.GavioException.ProviderUnavailableException;
import io.gavio.GavioException.ProviderException;
import io.gavio.GavioException.ProviderCancelledException;
import io.gavio.GavioException.RateLimitException;
import io.gavio.GavioException.ServerException;
import io.gavio.GavioException.TimeoutException;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.interceptors.Executor;
import io.gavio.interceptors.ExecutorPolicy;
import io.gavio.interceptors.InterceptorContext;
import java.security.SecureRandom;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.TimeUnit;
import java.util.function.Function;
import java.util.logging.Logger;

/** Retry the provider call on transient errors with capped exponential backoff (F-REL-01). */
public final class RetryInterceptor implements ExecutorPolicy {

    private static final Logger LOG = Logger.getLogger("gavio.retry");
    private static final SecureRandom RANDOM = new SecureRandom();

    private static final List<Class<? extends Throwable>> DEFAULT_RETRY_ON = List.of(
            RateLimitException.class,
            TimeoutException.class,
            ServerException.class,
            ProviderUnavailableException.class);

    private final int maxAttempts;
    private final long baseDelayMs;
    private final long maxDelayMs;
    private final long maxProviderDelayMs;
    private final boolean jitter;
    private final List<Class<? extends Throwable>> retryOn;
    private final Function<GavioRequest, String> scopeKey;
    private final Map<String, CooldownState> cooldowns = new HashMap<>();

    public RetryInterceptor(int maxAttempts, long baseDelayMs, long maxDelayMs, boolean jitter,
                            List<Class<? extends Throwable>> retryOn) {
        this(maxAttempts, baseDelayMs, maxDelayMs, jitter, retryOn, 60_000,
                request -> request.provider().name() + ":" + request.model());
    }

    public RetryInterceptor(int maxAttempts, long baseDelayMs, long maxDelayMs, boolean jitter,
                            List<Class<? extends Throwable>> retryOn, long maxProviderDelayMs,
                            Function<GavioRequest, String> scopeKey) {
        if (maxAttempts < 1) {
            throw new IllegalArgumentException("maxAttempts must be >= 1");
        }
        if (maxProviderDelayMs < 0 || maxProviderDelayMs > 86_400_000) {
            throw new IllegalArgumentException("maxProviderDelayMs must be between 0 and 86400000");
        }
        this.maxAttempts = maxAttempts;
        this.baseDelayMs = baseDelayMs;
        this.maxDelayMs = maxDelayMs;
        this.maxProviderDelayMs = maxProviderDelayMs;
        this.jitter = jitter;
        this.retryOn = retryOn != null ? List.copyOf(retryOn) : DEFAULT_RETRY_ON;
        this.scopeKey = scopeKey != null
                ? scopeKey
                : request -> request.provider().name() + ":" + request.model();
    }

    @Override
    public String name() {
        return "retry";
    }

    @Override
    public CompletableFuture<GavioResponse> around(
            GavioRequest request, InterceptorContext ctx, Executor callNext) {
        ctx.markFired(name());
        String scope = scopeKey.apply(request);
        Throwable lastError = null;
        for (int attempt = 1; attempt <= maxAttempts; attempt++) {
            long cooldownMs = reserveCooldownMillis(scope);
            if (cooldownMs > 0) {
                sleep(cooldownMs, request.cancellationToken());
            }
            try {
                return CompletableFuture.completedFuture(callNext.execute(request).join());
            } catch (Throwable wrapper) {
                Throwable error = unwrap(wrapper);
                Long providerDelayMs = error instanceof RateLimitException rateLimit
                        ? rateLimit.retryAfterMs() : null;
                if (providerDelayMs != null) {
                    extendCooldown(scope, providerDelayMs);
                }
                if (!shouldRetry(error)) {
                    throw asRuntime(error);
                }
                lastError = error;
                if (attempt >= maxAttempts) {
                    ctx.recordRetryCause(retryCause(attempt, error, false, null));
                    break;
                }
                if (providerDelayMs != null && providerDelayMs > maxProviderDelayMs) {
                    ctx.recordRetryCause(retryCause(attempt, error, false, null));
                    throw asRuntime(error);
                }
                ctx.incrementRetryCount();
                long delayMs = providerDelayMs == null ? delayMillis(attempt) : providerDelayMs;
                ctx.recordRetryCause(retryCause(attempt, error, true, delayMs));
                LOG.warning(String.format(
                        "retry: attempt %d/%d failed (%s); backing off %dms",
                        attempt, maxAttempts, error.getClass().getSimpleName(), delayMs));
                if (providerDelayMs == null) {
                    sleep(delayMs, request.cancellationToken());
                }
            }
        }
        throw asRuntime(lastError);
    }

    private static java.util.Map<String, Object> retryCause(
            int attempt, Throwable error, boolean retrying, Long delayMs) {
        java.util.Map<String, Object> cause = new java.util.LinkedHashMap<>();
        cause.put("attempt", attempt);
        cause.put("errorType", error.getClass().getSimpleName());
        cause.put("retrying", retrying);
        if (error instanceof ProviderException providerError) {
            if (providerError.statusCode() != null) cause.put("statusCode", providerError.statusCode());
            if (providerError.providerRequestId() != null) {
                cause.put("providerRequestId", providerError.providerRequestId());
            }
            if (providerError.retryAfterMs() != null) {
                cause.put("providerRetryAfterMs", providerError.retryAfterMs());
            }
        }
        if (delayMs != null) cause.put("delayMs", delayMs);
        return cause;
    }

    private boolean shouldRetry(Throwable error) {
        for (Class<? extends Throwable> type : retryOn) {
            if (type.isInstance(error)) {
                return true;
            }
        }
        return false;
    }

    private long delayMillis(int attempt) {
        long raw = baseDelayMs * (1L << (attempt - 1));
        long capped = Math.min(raw, maxDelayMs);
        if (jitter) {
            double frac = (RANDOM.nextInt(0xFFFF + 1)) / (double) 0xFFFF;
            capped = (long) (capped * frac);
        }
        return capped;
    }

    private synchronized long reserveCooldownMillis(String scope) {
        CooldownState state = cooldowns.get(scope);
        if (state == null) return 0;
        long now = System.nanoTime();
        if (now >= state.expiresAtNanos) {
            cooldowns.remove(scope);
            return 0;
        }
        long permitAt = Math.max(now, Math.max(state.cooldownUntilNanos, state.nextPermitAtNanos));
        state.nextPermitAtNanos = permitAt + state.spacingNanos;
        long waitNanos = permitAt - now;
        return waitNanos <= 0 ? 0 : Math.max(1, TimeUnit.NANOSECONDS.toMillis(waitNanos - 1) + 1);
    }

    private synchronized void extendCooldown(String scope, long providerDelayMs) {
        long boundedDelayMs = Math.min(providerDelayMs, maxProviderDelayMs);
        long now = System.nanoTime();
        long delayNanos = TimeUnit.MILLISECONDS.toNanos(boundedDelayMs);
        long deadline = now + delayNanos;
        long ttlNanos = TimeUnit.MILLISECONDS.toNanos(Math.max(60_000, Math.min(300_000, boundedDelayMs * 10)));
        CooldownState state = cooldowns.get(scope);
        if (state == null) {
            cooldowns.put(scope, new CooldownState(deadline, now, delayNanos, deadline + ttlNanos));
        } else {
            state.cooldownUntilNanos = Math.max(state.cooldownUntilNanos, deadline);
            state.spacingNanos = Math.max(state.spacingNanos, delayNanos);
            state.expiresAtNanos = Math.max(state.expiresAtNanos, state.cooldownUntilNanos + ttlNanos);
        }
    }

    private static final class CooldownState {
        private long cooldownUntilNanos;
        private long nextPermitAtNanos;
        private long spacingNanos;
        private long expiresAtNanos;

        private CooldownState(long cooldownUntilNanos, long nextPermitAtNanos,
                              long spacingNanos, long expiresAtNanos) {
            this.cooldownUntilNanos = cooldownUntilNanos;
            this.nextPermitAtNanos = nextPermitAtNanos;
            this.spacingNanos = spacingNanos;
            this.expiresAtNanos = expiresAtNanos;
        }
    }

    private static void sleep(long ms, io.gavio.CancellationToken cancellationToken) {
        if (ms <= 0) {
            return;
        }
        if (cancellationToken != null && cancellationToken.isCancelled()) {
            throw new ProviderCancelledException(false);
        }
        Thread thread = Thread.currentThread();
        AutoCloseable registration = cancellationToken == null
                ? () -> {}
                : cancellationToken.onCancel(thread::interrupt);
        try {
            Thread.sleep(ms);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            if (cancellationToken != null && cancellationToken.isCancelled()) {
                throw new ProviderCancelledException(false);
            }
            throw new CompletionException(e);
        } finally {
            try {
                registration.close();
            } catch (Exception ignored) {
                // Cancellation listener cleanup must not replace the retry outcome.
            }
        }
        if (cancellationToken != null && cancellationToken.isCancelled()) {
            throw new ProviderCancelledException(false);
        }
    }

    private static Throwable unwrap(Throwable t) {
        while (t instanceof CompletionException && t.getCause() != null) {
            t = t.getCause();
        }
        return t;
    }

    private static RuntimeException asRuntime(Throwable t) {
        return t instanceof RuntimeException re ? re : new CompletionException(t);
    }

    public static Builder builder() {
        return new Builder();
    }

    /** Fluent builder for {@link RetryInterceptor}. */
    public static final class Builder {
        private int maxAttempts = 3;
        private long baseDelayMs = 500;
        private long maxDelayMs = 10_000;
        private long maxProviderDelayMs = 60_000;
        private boolean jitter = true;
        private List<Class<? extends Throwable>> retryOn;
        private Function<GavioRequest, String> scopeKey;

        public Builder maxAttempts(int maxAttempts) {
            this.maxAttempts = maxAttempts;
            return this;
        }

        public Builder baseDelayMs(long baseDelayMs) {
            this.baseDelayMs = baseDelayMs;
            return this;
        }

        public Builder maxDelayMs(long maxDelayMs) {
            this.maxDelayMs = maxDelayMs;
            return this;
        }

        public Builder maxProviderDelayMs(long maxProviderDelayMs) {
            this.maxProviderDelayMs = maxProviderDelayMs;
            return this;
        }

        public Builder scopeKey(Function<GavioRequest, String> scopeKey) {
            this.scopeKey = scopeKey;
            return this;
        }

        public Builder jitter(boolean jitter) {
            this.jitter = jitter;
            return this;
        }

        public Builder retryOn(List<Class<? extends Throwable>> retryOn) {
            this.retryOn = retryOn;
            return this;
        }

        public RetryInterceptor build() {
            return new RetryInterceptor(maxAttempts, baseDelayMs, maxDelayMs, jitter, retryOn,
                    maxProviderDelayMs, scopeKey);
        }
    }
}
