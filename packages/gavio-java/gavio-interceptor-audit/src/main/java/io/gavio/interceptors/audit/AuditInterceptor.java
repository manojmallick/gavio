package io.gavio.interceptors.audit;

import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.interceptors.Interceptor;
import io.gavio.interceptors.InterceptorContext;
import io.gavio.interceptors.audit.sinks.StdoutSink;
import io.gavio.prompts.ClassifierJudgeAuditEntry;
import io.gavio.prompts.ClassifierJudgeAuditSink;
import io.gavio.types.CacheType;
import io.gavio.types.PromptLineage;
import io.gavio.types.ToolCall;
import io.gavio.types.TokenUsage;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.UUID;
import java.util.logging.Level;
import java.util.logging.Logger;

/**
 * Captures a full record of every call (F-OBS-01).
 *
 * <p>Register this as the outermost interceptor so its {@code after} runs last
 * and sees the final, fully-processed response. It hashes the (already PII-
 * redacted) prompt in {@code before} and the response in {@code after} — content
 * is never stored, only digests and metadata.
 */
public final class AuditInterceptor implements Interceptor, ClassifierJudgeAuditSink {

    private static final Logger LOG = Logger.getLogger("gavio.audit");
    private static final String PROMPT_HASH_KEY = "audit_prompt_hash";
    private static final String LINEAGE_KEY = "audit_lineage";
    private static final String SUBJECT_ID_KEY = "audit_subject_id";
    private static final String STARTED_NS_KEY = "audit_started_ns";
    private static final String PROVIDER_KEY = "audit_provider";
    private static final String MODEL_KEY = "audit_model";
    private static final String WRITTEN_KEY = "audit_written";

    private final AuditSink sink;
    private final boolean hashChain;
    private String lastHash = "";

    public AuditInterceptor() {
        this(new StdoutSink(), false);
    }

    public AuditInterceptor(AuditSink sink) {
        this(sink, false);
    }

    public AuditInterceptor(AuditSink sink, boolean hashChain) {
        this.sink = sink != null ? sink : new StdoutSink();
        this.hashChain = hashChain;
    }

    @Override
    public String name() {
        return "audit";
    }

    @Override
    public boolean dryRunSafe() {
        return true;
    }

    @Override
    public CompletableFuture<GavioRequest> before(GavioRequest request, InterceptorContext ctx) {
        ctx.state().put(PROMPT_HASH_KEY, AuditRecord.hashText(request.promptText()));
        ctx.state().put(STARTED_NS_KEY, System.nanoTime());
        ctx.state().put(PROVIDER_KEY, request.provider().value());
        ctx.state().put(MODEL_KEY, request.model());
        if (request.lineage() != null) {
            ctx.state().put(LINEAGE_KEY, request.lineage());
        }
        Object subjectId = request.metadata().get("subject_id");
        if (subjectId != null) {
            ctx.state().put(SUBJECT_ID_KEY, subjectId.toString());
        }
        return CompletableFuture.completedFuture(request);
    }

    @Override
    public CompletableFuture<GavioResponse> after(GavioResponse response, InterceptorContext ctx) {
        Object promptHash = ctx.state().get(PROMPT_HASH_KEY);
        Object lineage = ctx.state().get(LINEAGE_KEY);
        Object subjectId = ctx.state().get(SUBJECT_ID_KEY);
        CacheType ct = response.cacheType();
        AuditRecord record = AuditRecord.builder()
                .traceId(response.traceId())
                .parentTraceId(ctx.parentTraceId())
                .agentId(ctx.agentId())
                .sessionId(ctx.sessionId())
                .subjectId(subjectId != null ? subjectId.toString() : null)
                .timestampUtc(AuditRecord.nowUtc())
                .provider(response.provider())
                .model(response.model())
                .modelVersion(response.modelVersion())
                .promptHash(promptHash != null ? promptHash.toString() : "")
                .responseHash(AuditRecord.hashText(response.content()))
                .tokenUsage(response.usage())
                .costUsd(response.costUsd())
                .latencyMs(response.latencyMs())
                .piiEntityTypes(new ArrayList<>(ctx.piiEntityTypes()))
                .piiEntityCounts(new HashMap<>(ctx.piiEntityCounts()))
                .interceptorsFired(new ArrayList<>(ctx.interceptorsFired()))
                .cacheHit(response.cacheHit())
                .cacheType(ct != null ? ct.value() : null)
                .guardrailOutcome(ctx.guardrailOutcome())
                .riskScore(ctx.riskScore())
                .lineage(lineage instanceof PromptLineage pl ? pl : null)
                .toolCalls(toolCallDigests(response))
                .mcpCalls(mcpGovernanceEvents(ctx))
                .loopGuard(ctx.loopGuard())
                .rootRunId(ctx.rootRunId())
                .retryCount(ctx.retryCount())
                .status("ok")
                .dataResidency(dataResidencyEvents(ctx))
                .build();
        record = appendRecord(record, false);
        ctx.state().put(WRITTEN_KEY, true);
        GavioResponse withAudit = response.withAudit(record);
        return CompletableFuture.completedFuture(withAudit);
    }

    @Override
    public void onError(Throwable error, InterceptorContext ctx) {
        if (Boolean.TRUE.equals(ctx.state().get(WRITTEN_KEY))) {
            return;
        }
        Object started = ctx.state().get(STARTED_NS_KEY);
        long latencyMs = started instanceof Number n
                ? Math.max(0, (System.nanoTime() - n.longValue()) / 1_000_000L)
                : 0;
        boolean blocked = "FAIL".equals(ctx.guardrailOutcome())
                || (ctx.loopGuard() != null && "stop".equals(ctx.loopGuard().get("action")))
                || Boolean.TRUE.equals(ctx.state().get("data_residency_blocked"))
                || Boolean.TRUE.equals(ctx.state().get("mcp_governance_blocked"));
        String status = blocked ? "blocked" : "error";
        Object promptHash = ctx.state().get(PROMPT_HASH_KEY);
        Object provider = ctx.state().get(PROVIDER_KEY);
        Object model = ctx.state().get(MODEL_KEY);
        AuditRecord record = AuditRecord.builder()
                .traceId(ctx.traceId())
                .parentTraceId(ctx.parentTraceId())
                .agentId(ctx.agentId())
                .sessionId(ctx.sessionId())
                .timestampUtc(AuditRecord.nowUtc())
                .provider(provider != null ? provider.toString() : "unknown")
                .model(model != null ? model.toString() : "unknown")
                .promptHash(promptHash != null ? promptHash.toString() : AuditRecord.hashText(""))
                .responseHash(AuditRecord.hashText(""))
                .tokenUsage(new TokenUsage())
                .latencyMs(latencyMs)
                .interceptorsFired(new ArrayList<>(ctx.interceptorsFired()))
                .guardrailOutcome(ctx.guardrailOutcome())
                .mcpCalls(mcpGovernanceEvents(ctx))
                .loopGuard(ctx.loopGuard())
                .rootRunId(ctx.rootRunId())
                .retryCount(ctx.retryCount())
                .status(status)
                .errorType(error.getClass().getSimpleName())
                .dataResidency(dataResidencyEvents(ctx))
                .build();
        appendRecord(record, false);
        ctx.state().put(WRITTEN_KEY, true);
    }

    @Override
    public CompletableFuture<Void> recordJudgeVerdict(ClassifierJudgeAuditEntry entry) {
        if (!hashChain) {
            return CompletableFuture.failedFuture(
                    new IllegalStateException("classifier judge audit requires hashChain=true"));
        }
        AuditRecord record = AuditRecord.builder()
                .traceId(UUID.randomUUID().toString())
                .provider("classifier_judge")
                .model(entry.result().adapter() != null ? entry.result().adapter() : "unknown")
                .timestampUtc(AuditRecord.nowUtc())
                .promptHash(entry.promptHash())
                .responseHash(entry.responseHash())
                .classifierJudge(entry.toMap())
                .build();
        try {
            appendRecord(record, true);
            return CompletableFuture.completedFuture(null);
        } catch (Throwable error) {
            return CompletableFuture.failedFuture(error);
        }
    }

    /** Serialize chain linkage and sink writes; a failed write never advances the chain. */
    private synchronized AuditRecord appendRecord(AuditRecord unlinked, boolean strict) {
        AuditRecord record = unlinked.withPreviousHash(hashChain ? lastHash : "");
        try {
            sink.write(record).join();
        } catch (Exception error) {
            if (strict) {
                throw new java.util.concurrent.CompletionException(error);
            }
            // Auditing must never break a normal gateway call.
            LOG.log(Level.WARNING, "audit sink write failed for trace " + record.traceId(), error);
            return record;
        }
        if (hashChain) lastHash = record.contentHash();
        return record;
    }

    /** Name and arguments hash of each tool call the response requested — never the arguments. */
    private static List<AuditRecord.ToolCallDigest> toolCallDigests(GavioResponse response) {
        List<AuditRecord.ToolCallDigest> digests = new ArrayList<>();
        for (ToolCall call : response.toolCalls()) {
            digests.add(new AuditRecord.ToolCallDigest(call.name(), call.argumentsHash()));
        }
        return digests;
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> dataResidencyEvents(InterceptorContext ctx) {
        Object value = ctx.state().get("data_residency_events");
        if (!(value instanceof List<?> events)) {
            return List.of();
        }
        List<Map<String, Object>> copied = new ArrayList<>();
        for (Object event : events) {
            if (event instanceof Map<?, ?> map) {
                Map<String, Object> metadata = new HashMap<>();
                for (Map.Entry<?, ?> entry : map.entrySet()) {
                    if (entry.getKey() instanceof String key) metadata.put(key, entry.getValue());
                }
                copied.add(metadata);
            }
        }
        return copied;
    }

    private static List<Map<String, Object>> mcpGovernanceEvents(InterceptorContext ctx) {
        Object raw = ctx.state().get("mcp_governance_events");
        if (!(raw instanceof List<?> events)) {
            return List.of();
        }
        List<Map<String, Object>> out = new ArrayList<>();
        for (Object event : events) {
            if (!(event instanceof Map<?, ?> map)) {
                continue;
            }
            Map<String, Object> copy = new LinkedHashMap<>();
            for (Map.Entry<?, ?> entry : map.entrySet()) {
                if (entry.getKey() instanceof String key) {
                    copy.put(key, entry.getValue());
                }
            }
            out.add(copy);
        }
        return out;
    }

    public static Builder builder() {
        return new Builder();
    }

    /** Fluent builder for {@link AuditInterceptor}. */
    public static final class Builder {
        private AuditSink sink = new StdoutSink();
        private boolean hashChain = false;

        public Builder sink(AuditSink sink) {
            this.sink = sink;
            return this;
        }

        public Builder hashChain(boolean hashChain) {
            this.hashChain = hashChain;
            return this;
        }

        public AuditInterceptor build() {
            return new AuditInterceptor(sink, hashChain);
        }
    }
}
