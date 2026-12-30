package io.gavio.interceptors;

import java.util.concurrent.CompletableFuture;

/** Incremental post-interceptor for provider stream chunks. */
public interface StreamingInterceptor extends Interceptor {

    /**
     * Inspect one provider chunk and return text that is safe to append.
     * A hard policy breach returns a stop decision with an error. The gateway
     * emits any safe prefix, cancels upstream demand, then signals that error.
     */
    CompletableFuture<StreamDecision> onStreamChunk(
            String chunk, StreamJudgeContext stream, InterceptorContext ctx);
}
