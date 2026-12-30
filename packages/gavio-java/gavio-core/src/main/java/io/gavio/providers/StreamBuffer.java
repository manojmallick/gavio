package io.gavio.providers;

import io.gavio.GavioException.ConfigurationException;
import io.gavio.interceptors.InterceptorContext;
import io.gavio.interceptors.StreamDecision;
import io.gavio.interceptors.StreamJudgeContext;
import io.gavio.interceptors.StreamingInterceptor;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.Flow;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.function.BiConsumer;

/**
 * Accumulate a provider stream for post-interceptors (F-REL-06).
 *
 * <p>Post-interceptors (guardrails, PII restore, audit) need the <em>complete</em>
 * response, so a streamed reply is buffered in full before the post pipeline runs
 * and before any chunk reaches the caller. This trades first-token latency for the
 * guarantee that every interceptor sees — and can rewrite or block — the whole
 * response.
 *
 * <p>Lives in core (not the reliability module) because the core {@code Gateway}
 * uses it and core cannot depend on the reliability module.
 */
public final class StreamBuffer {

    private final StringBuilder sb = new StringBuilder();

    /** Add one streamed chunk. */
    public synchronized void append(String chunk) {
        sb.append(chunk);
    }

    /** The full buffered response so far. */
    public synchronized String text() {
        return sb.toString();
    }

    /** Total buffered length in characters. */
    public synchronized int length() {
        return sb.length();
    }

    /** Subscribe to a provider stream and accumulate every chunk. */
    public static CompletableFuture<StreamBuffer> collect(Flow.Publisher<String> publisher) {
        StreamBuffer buffer = new StreamBuffer();
        CompletableFuture<StreamBuffer> done = new CompletableFuture<>();
        publisher.subscribe(new Flow.Subscriber<>() {
            @Override
            public void onSubscribe(Flow.Subscription subscription) {
                subscription.request(Long.MAX_VALUE);
            }

            @Override
            public void onNext(String item) {
                buffer.append(item);
            }

            @Override
            public void onError(Throwable throwable) {
                done.completeExceptionally(throwable);
            }

            @Override
            public void onComplete() {
                done.complete(buffer);
            }
        });
        return done;
    }

    /**
     * Collect provider chunks while running streaming post-interceptors with
     * one-at-a-time demand. A hard-stop decision cancels upstream and completes
     * with the safe prefix already accumulated.
     */
    public static CompletableFuture<StreamBuffer> collectJudged(
            Flow.Publisher<String> publisher,
            List<StreamingInterceptor> interceptors,
            InterceptorContext ctx,
            BiConsumer<String, Throwable> onStop) {
        JudgedSubscriber subscriber = new JudgedSubscriber(interceptors, ctx, onStop);
        try {
            publisher.subscribe(subscriber);
        } catch (Throwable error) {
            subscriber.fail(error);
        }
        return subscriber.done;
    }

    private static final class JudgedSubscriber implements Flow.Subscriber<String> {
        private final List<StreamingInterceptor> interceptors;
        private final InterceptorContext ctx;
        private final BiConsumer<String, Throwable> onStop;
        private final StreamBuffer buffer = new StreamBuffer();
        private final CompletableFuture<StreamBuffer> done = new CompletableFuture<>();
        private final StringBuilder rawText = new StringBuilder();
        private final StringBuilder outputText = new StringBuilder();
        private final Map<String, Object> state = new HashMap<>();
        private Flow.Subscription subscription;
        private CompletableFuture<Void> processing = CompletableFuture.completedFuture(null);
        private int chunkIndex;
        private boolean terminal;

        private JudgedSubscriber(
                List<StreamingInterceptor> interceptors,
                InterceptorContext ctx,
                BiConsumer<String, Throwable> onStop) {
            this.interceptors = List.copyOf(interceptors);
            this.ctx = ctx;
            this.onStop = onStop;
        }

        @Override
        public void onSubscribe(Flow.Subscription value) {
            if (subscription != null) {
                value.cancel();
                return;
            }
            subscription = value;
            value.request(1);
        }

        @Override
        public void onNext(String item) {
            if (terminal) {
                return;
            }
            rawText.append(item);
            CompletableFuture<JudgedText> judged = apply(item, 0, false);
            processing = judged.thenAcceptAsync(result -> {
                buffer.append(result.text());
                outputText.append(result.text());
                chunkIndex++;
                if (result.stop() != null) {
                    terminal = true;
                    try {
                        subscription.cancel();
                    } catch (RuntimeException ignored) {
                        // Preserve the policy stop if provider cancellation also fails.
                    }
                    onStop.accept(result.stop().interceptorName(), result.stop().error());
                    done.complete(buffer);
                } else {
                    subscription.request(1);
                }
            });
            processing.whenComplete((ignored, error) -> {
                if (error != null) {
                    fail(error);
                }
            });
        }

        @Override
        public void onError(Throwable error) {
            fail(error);
        }

        @Override
        public void onComplete() {
            if (terminal) {
                return;
            }
            processing.whenCompleteAsync((ignored, error) -> {
                if (error != null) {
                    fail(error);
                    return;
                }
                if (terminal) {
                    return;
                }
                finish(0);
            });
        }

        private CompletableFuture<JudgedText> apply(String text, int startIndex, boolean finalChunk) {
            if (startIndex >= interceptors.size()) {
                return CompletableFuture.completedFuture(new JudgedText(text, null));
            }
            StreamingInterceptor interceptor = interceptors.get(startIndex);
            StreamJudgeContext stream = new StreamJudgeContext(
                    rawText.toString(), outputText.toString(), chunkIndex, state, finalChunk);
            CompletableFuture<StreamDecision> decision;
            try {
                decision = interceptor.onStreamChunk(text, stream, ctx);
            } catch (Throwable error) {
                return CompletableFuture.failedFuture(error);
            }
            if (decision == null) {
                return CompletableFuture.failedFuture(new ConfigurationException(
                        "stream interceptor " + interceptor.name() + " returned a null future"));
            }
            return decision.thenCompose(value -> {
                if (value == null) {
                    return CompletableFuture.failedFuture(new ConfigurationException(
                            "stream interceptor " + interceptor.name() + " returned a null decision"));
                }
                if (value.stop()) {
                    return CompletableFuture.completedFuture(new JudgedText(
                            value.text(), new StreamStop(interceptor.name(), value.error())));
                }
                return apply(value.text(), startIndex + 1, false);
            });
        }

        private void finish(int index) {
            if (index >= interceptors.size()) {
                terminal = true;
                done.complete(buffer);
                return;
            }
            apply("", index, true).whenCompleteAsync((result, error) -> {
                if (error != null) {
                    fail(error);
                    return;
                }
                buffer.append(result.text());
                outputText.append(result.text());
                if (result.stop() != null) {
                    terminal = true;
                    onStop.accept(result.stop().interceptorName(), result.stop().error());
                    done.complete(buffer);
                    return;
                }
                finish(index + 1);
            });
        }

        private void fail(Throwable error) {
            if (terminal) {
                return;
            }
            terminal = true;
            if (subscription != null) {
                subscription.cancel();
            }
            done.completeExceptionally(error);
        }
    }

    private record StreamStop(String interceptorName, Throwable error) {
    }

    private record JudgedText(String text, StreamStop stop) {
    }
}
