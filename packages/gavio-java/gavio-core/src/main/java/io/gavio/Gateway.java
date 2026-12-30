package io.gavio;

import io.gavio.GavioException.ConfigurationException;
import io.gavio.GavioException.ProviderCancelledException;
import io.gavio.inspector.Inspector;
import io.gavio.inspector.TraceEmitter;
import io.gavio.interceptors.Executor;
import io.gavio.interceptors.ExecutorPolicy;
import io.gavio.interceptors.Interceptor;
import io.gavio.interceptors.InterceptorChain;
import io.gavio.interceptors.InterceptorContext;
import io.gavio.interceptors.StreamingInterceptor;
import io.gavio.providers.ProviderAdapter;
import io.gavio.residency.ResidencyPolicy;
import io.gavio.providers.StreamBuffer;
import io.gavio.types.Message;
import io.gavio.types.Provider;
import io.gavio.types.ToolChoice;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.Flow;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

/**
 * The entry point. Wires interceptors around a provider adapter.
 *
 * <p>Build via {@link Gateway#builder()}. A single instance is safe to share
 * across threads — per-request state lives in an {@link InterceptorContext}
 * created fresh for every call.
 *
 * <p>Plain pre/post interceptors are separated from executor-wrapping
 * {@link ExecutorPolicy} instances; policies are composed around the provider
 * executor (first-registered = outermost), exactly like the Python gateway.
 */
public final class Gateway {

    private static final String ACTIVE_ADAPTER_KEY = "gavio:active-provider-adapter";

    private final ProviderAdapter adapter;
    private final String model;
    private final boolean dryRun;
    private final List<ExecutorPolicy> policies;
    private final InterceptorChain chain;
    private final Inspector inspector;
    private final RootRunResolver rootRunResolver = new RootRunResolver();
    private final Map<String, Object> controlPlaneConfig;

    Gateway(ProviderAdapter adapter, String model, List<Interceptor> interceptors, boolean dryRun) {
        this(adapter, model, interceptors, dryRun, null);
    }

    Gateway(ProviderAdapter adapter, String model, List<Interceptor> interceptors,
            boolean dryRun, Inspector inspector) {
        this(adapter, model, interceptors, dryRun, inspector, null);
    }

    Gateway(ProviderAdapter adapter, String model, List<Interceptor> interceptors,
            boolean dryRun, Inspector inspector, Map<String, Object> controlPlaneConfig) {
        this.adapter = adapter;
        this.model = model;
        this.dryRun = dryRun;
        this.inspector = inspector;
        this.controlPlaneConfig = controlPlaneConfig;
        this.policies = new ArrayList<>();
        List<Interceptor> regular = new ArrayList<>();
        for (Interceptor i : interceptors) {
            if (i instanceof ExecutorPolicy p) {
                policies.add(p);
            } else {
                regular.add(i);
            }
        }
        List<ExecutorPolicy> orderedPolicies = new ArrayList<>();
        for (ExecutorPolicy policy : policies) {
            if (!policy.strictReservationInnermost()) orderedPolicies.add(policy);
        }
        for (ExecutorPolicy policy : policies) {
            if (policy.strictReservationInnermost()) orderedPolicies.add(policy);
        }
        policies.clear();
        policies.addAll(orderedPolicies);
        this.chain = new InterceptorChain(regular);
        if (inspector != null) {
            // POST /api/replay re-fires through this gateway's complete(), so a
            // replayed request always runs the full interceptor chain (F-DX-11).
            inspector.setReplayHandler(this::replay);
        }
    }

    /** Replay handler wired into the inspector — builds a request and re-fires it. */
    private CompletableFuture<GavioResponse> replay(
            List<Message> messages, String replayModel,
            Map<String, Object> metadata, Map<String, Object> options) {
        GavioRequest.Builder builder = GavioRequest.builder()
                .messages(messages)
                .model(replayModel != null ? replayModel : model)
                .provider(Provider.coerce(adapter.providerName()));
        if (metadata != null) {
            metadata.forEach(builder::metadata);
        }
        if (options != null) {
            options.forEach(builder::option);
        }
        return complete(builder.build());
    }

    public static GavioBuilder builder() {
        return new GavioBuilder();
    }

    public String model() {
        return model;
    }

    public String providerName() {
        return adapter.providerName();
    }

    /** The inspector wired at build time, or null when inspection is disabled (F-DX-09). */
    public Inspector inspector() {
        return inspector;
    }

    /** Runtime config loaded from the optional self-hosted control plane, or null. */
    public Map<String, Object> controlPlaneConfig() {
        return controlPlaneConfig;
    }

    private InterceptorContext contextForRequest(GavioRequest request) {
        String rootRunId = rootRunResolver.resolve(request.traceId(), request.parentTraceId(), request.metadata());
        return InterceptorContext.fromRequest(request, dryRun, rootRunId);
    }

    private TraceEmitter newEmitter() {
        return inspector == null ? null : inspector.newEmitter();
    }

    public CompletableFuture<GavioResponse> complete(GavioRequest request) {
        InterceptorContext ctx = contextForRequest(request);
        TraceEmitter emitter = newEmitter();
        Executor executor = buildExecutor(ctx, adapter::complete, emitter);
        return chain.execute(request, ctx, executor, emitter);
    }

    /** Convenience overload matching the Python {@code complete(messages, ...)}. */
    public CompletableFuture<GavioResponse> complete(List<Message> messages) {
        return complete(GavioRequest.builder()
                .messages(messages)
                .model(model)
                .provider(Provider.coerce(adapter.providerName()))
                .build());
    }

    public CompletableFuture<GavioResponse> complete(
            List<Message> messages, String agentId, Map<String, Object> options) {
        GavioRequest.Builder b = GavioRequest.builder()
                .messages(messages)
                .model(model)
                .provider(Provider.coerce(adapter.providerName()))
                .agentId(agentId);
        if (options != null) {
            options.forEach(b::option);
        }
        return complete(b.build());
    }

    /**
     * Complete a conversation that may call tools (F-ADP-03). {@code tools} declares what the model
     * may call and {@code toolChoice} steers it; read {@link GavioResponse#toolCalls()} and answer
     * with tool-role messages. Either argument may be null.
     *
     * <p>Named {@code completeWithTools} rather than overloading {@code complete}, so existing
     * {@code complete(messages, null, null)} calls stay unambiguous.
     */
    public CompletableFuture<GavioResponse> completeWithTools(
            List<Message> messages, List<Map<String, Object>> tools, ToolChoice toolChoice) {
        return complete(GavioRequest.builder()
                .messages(messages)
                .model(model)
                .provider(Provider.coerce(adapter.providerName()))
                .tools(tools)
                .toolChoice(toolChoice)
                .build());
    }

    /**
     * Stream approved output after full post-processing. Streaming interceptors
     * inspect chunks as they arrive and may stop generation on a hard breach
     * (F-REL-10). Only strict reservation policies wrap the stream.
     */
    public Flow.Publisher<String> stream(GavioRequest request) {
        if (request.hasTools()) {
            // Streamed chunks carry text only; refuse rather than silently drop the tools.
            throw new ConfigurationException(
                    "stream() does not support tools (streaming tool-call deltas are not supported); use complete()");
        }
        InterceptorContext ctx = contextForRequest(request);
        ctx.state().put("gavio:streaming", true);
        long started = System.nanoTime();
        List<StreamingInterceptor> streamingInterceptors = chain.streamingInterceptors().stream()
                .filter(interceptor -> !ctx.dryRun() || interceptor.dryRunSafe())
                .toList();
        AtomicReference<StreamStop> streamStop = new AtomicReference<>();
        Executor bufferingExecutor = req -> StreamBuffer.collectJudged(
                        adapter.stream(req), streamingInterceptors, ctx,
                        (name, error) -> {
                            streamStop.set(new StreamStop(name, error));
                            ctx.state().put("gavio:stream-stop", Map.of(
                                    "interceptorName", name, "error", error));
                        })
                .thenApply(buffer -> adapter.buildStreamResponse(req, buffer.text(), started));
        // The streaming path shares chain.execute, so it emits the same span
        // events as complete(): trace.start, interceptor.*, provider.call.*,
        // trace.end (F-DX-09).
        TraceEmitter emitter = newEmitter();
        CompletableFuture<GavioResponse> responseFuture =
                chain.execute(request, ctx, buildExecutor(ctx, bufferingExecutor, emitter, true), emitter);

        return subscriber -> subscriber.onSubscribe(new Flow.Subscription() {
            private boolean served = false;

            @Override
            public void request(long n) {
                if (served || n <= 0) {
                    return;
                }
                served = true;
                responseFuture.whenComplete((response, error) -> {
                    if (error != null) {
                        subscriber.onError(unwrapFutureError(error));
                    } else {
                        subscriber.onNext(response.content());
                        StreamStop stopped = streamStop.get();
                        if (stopped == null) {
                            subscriber.onComplete();
                        } else {
                            subscriber.onError(stopped.error());
                        }
                    }
                });
            }

            @Override
            public void cancel() {
                served = true;
            }
        });
    }

    private static Throwable unwrapFutureError(Throwable error) {
        Throwable current = error;
        while (current instanceof CompletionException && current.getCause() != null) {
            current = current.getCause();
        }
        return current;
    }

    private record StreamStop(String interceptorName, Throwable error) {
    }

    /** Convenience overload matching {@code complete(messages)}. */
    public Flow.Publisher<String> stream(List<Message> messages) {
        return stream(GavioRequest.builder()
                .messages(messages)
                .model(model)
                .provider(Provider.coerce(adapter.providerName()))
                .build());
    }

    /**
     * Embed texts through the same interceptor pipeline as completions (F-SEC-10).
     *
     * <p>Every input runs the full pre-interceptor chain — PII guard included —
     * before the provider's embedding API is called, and the post chain (audit,
     * metrics) runs on the way out. The response carries one vector per input in
     * {@link GavioResponse#embeddings()} and empty {@code content}.
     */
    public CompletableFuture<GavioResponse> embed(List<String> texts) {
        return embed(texts, null, null, null, null, null);
    }

    /** Full-argument overload of {@link #embed(List)}; any argument may be null. */
    public CompletableFuture<GavioResponse> embed(
            List<String> texts, String embedModel, String agentId,
            String parentTraceId, String sessionId, Map<String, Object> metadata) {
        return embed(texts, embedModel, agentId, parentTraceId, sessionId, metadata, null);
    }

    /** Full-argument embedding overload with an optional residency selector (F-RES-01). */
    public CompletableFuture<GavioResponse> embed(
            List<String> texts, String embedModel, String agentId,
            String parentTraceId, String sessionId, Map<String, Object> metadata, Object residency) {
        GavioRequest.Builder builder = GavioRequest.builder()
                .model(embedModel != null ? embedModel : model)
                .provider(Provider.coerce(adapter.providerName()))
                .agentId(agentId)
                .parentTraceId(parentTraceId)
                .sessionId(sessionId)
                .residency(residency);
        for (String text : texts) {
            builder.message("user", text);
        }
        if (metadata != null) {
            metadata.forEach(builder::metadata);
        }
        builder.metadata("call_type", "embedding");
        GavioRequest request = builder.build();
        InterceptorContext ctx = contextForRequest(request);
        TraceEmitter emitter = newEmitter();
        Executor executor = buildExecutor(ctx, adapter::embed, emitter);
        return chain.execute(request, ctx, executor, emitter);
    }

    public CompletableFuture<Boolean> healthCheck() {
        return adapter.healthCheck();
    }

    private Executor buildExecutor(InterceptorContext ctx) {
        return buildExecutor(ctx, adapter::complete, null);
    }

    /** Compose the executor policies around a provider call — {@code adapter::complete}
     * for completions, {@code adapter::embed} for embeddings (F-SEC-10). */
    private Executor buildExecutor(InterceptorContext ctx, Executor call) {
        return buildExecutor(ctx, call, null);
    }

    /** Compose executor policies around a provider call instrumented per attempt. */
    private Executor buildExecutor(InterceptorContext ctx, Executor call, TraceEmitter emitter) {
        return buildExecutor(ctx, call, emitter, false);
    }

    /** Compose all executor policies or only strict reservations around a provider call. */
    private Executor buildExecutor(
            InterceptorContext ctx, Executor call, TraceEmitter emitter, boolean strictReservationsOnly) {
        AtomicInteger attempts = new AtomicInteger();
        Executor executor = request -> {
            Object selectedValue = ctx.state().get(ACTIVE_ADAPTER_KEY);
            ProviderAdapter activeAdapter = selectedValue instanceof ProviderAdapter selected ? selected : adapter;
            activeAdapter.requirePdfSupport(request);
            ResidencyPolicy.enforce(
                    request,
                    activeAdapter.requestEndpointRegions(request).orElseGet(activeAdapter::endpointRegions),
                    ctx);
            if (request.cancellationToken() != null && request.cancellationToken().isCancelled()) {
                Object priorDispatches = ctx.state().get("gavio:provider-dispatch-count");
                boolean dispatched = priorDispatches instanceof Number number && number.intValue() > 0;
                throw new ProviderCancelledException(dispatched);
            }
            Object value = ctx.state().get("gavio:provider-dispatch-count");
            int count = value instanceof Number number ? number.intValue() : 0;
            ctx.state().put("gavio:provider-dispatch-count", count + 1);
            Executor selectedCall = activeAdapter == adapter ? call : activeAdapter::complete;
            Executor instrumented = emitter == null
                    ? selectedCall
                    : instrumentProviderCall(selectedCall, emitter, attempts, ctx);
            return instrumented.execute(request);
        };
        // Wrap so the first-registered policy ends up outermost.
        List<ExecutorPolicy> activePolicies = strictReservationsOnly
                ? policies.stream().filter(ExecutorPolicy::strictReservationInnermost).toList()
                : policies;
        for (int i = activePolicies.size() - 1; i >= 0; i--) {
            executor = wrapPolicy(activePolicies.get(i), executor, ctx);
        }
        return executor;
    }

    private static Executor instrumentProviderCall(
            Executor inner, TraceEmitter emitter, AtomicInteger attempts, InterceptorContext ctx) {
        return request -> {
            int attempt = attempts.incrementAndGet();
            emitter.providerCallStart(request, attempt, ctx);
            long started = System.nanoTime();
            try {
                return inner.execute(request).whenComplete((response, error) -> {
                    if (error != null) {
                        emitter.providerCallError(System.nanoTime() - started, unwrap(error), attempt);
                    } else {
                        emitter.providerCallEnd(System.nanoTime() - started, response, attempt);
                    }
                });
            } catch (Throwable error) {
                emitter.providerCallError(System.nanoTime() - started, unwrap(error), attempt);
                throw error;
            }
        };
    }

    private static Throwable unwrap(Throwable error) {
        if (error instanceof CompletionException ce && ce.getCause() != null) {
            return ce.getCause();
        }
        return error;
    }

    private static Executor wrapPolicy(ExecutorPolicy policy, Executor inner, InterceptorContext ctx) {
        return request -> {
            if (ctx.dryRun() && !policy.dryRunSafe()) {
                return inner.execute(request);
            }
            return policy.around(request, ctx, inner);
        };
    }
}
