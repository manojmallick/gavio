package io.gavio.providers;

import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.PricingProvider;
import io.gavio.toolcalling.ProviderCompletion;
import io.gavio.types.TokenUsage;
import java.util.Map;
import java.util.List;

/** Base adapter sharing a pricing provider and a response builder. */
public abstract class AbstractProviderAdapter implements ProviderAdapter {

    protected final PricingProvider pricing;

    protected AbstractProviderAdapter(PricingProvider pricing) {
        this.pricing = pricing != null ? pricing : new PricingProvider();
    }

    /**
     * Build a response from a fully buffered stream (F-REL-06). Streamed chunks
     * carry text only, so token usage is estimated from prompt + content.
     */
    @Override
    public GavioResponse buildStreamResponse(GavioRequest request, String content, long startedNanos) {
        TokenUsage usage = new TokenUsage(
                PricingProvider.estimateTokens(request.promptText()),
                PricingProvider.estimateTokens(content));
        String mv = reportedModelVersion().orElse(request.model());
        return buildResponse(request, content, usage, mv, startedNanos, null, "chat", "estimated-from-text");
    }

    /**
     * Build an embedding response (F-SEC-10) — empty content, one vector per
     * input message, prompt-only token usage.
     */
    protected GavioResponse buildEmbedResponse(
            GavioRequest request,
            List<List<Double>> vectors,
            TokenUsage usage,
            String modelVersion,
            long startedNanos) {
        return buildResponse(request, "", usage, modelVersion, startedNanos, null, "embedding", "provider-reported")
                .withEmbeddings(vectors);
    }

    /**
     * Build a response from a parsed provider completion, tool calls and finish reason included
     * (F-ADP-03).
     */
    protected GavioResponse buildCompletionResponse(
            GavioRequest request, ProviderCompletion completion, long startedNanos) {
        GavioResponse response = buildResponse(request, completion.content(), completion.usage(),
                completion.modelVersion(), startedNanos, null, "chat", completion.usageBasis())
                .withToolCalls(completion.toolCalls())
                .withFinishReason(completion.finishReason());
        if (completion.providerRequestId() != null) {
            response = response.withMetadata("providerRequestId", completion.providerRequestId());
        }
        if (completion.providerStatusCode() != null) {
            response = response.withMetadata("providerStatusCode", completion.providerStatusCode());
        }
        return response;
    }

    protected GavioResponse buildCompletionResponse(
            GavioRequest request, ProviderCompletion completion, long startedNanos,
            Map<String, Object> rawUsageBreakdown) {
        PricingProvider.UsageBreakdown breakdown = null;
        if (rawUsageBreakdown != null) {
            breakdown = new PricingProvider.UsageBreakdown(
                    asLong(rawUsageBreakdown.get("inputTokens")),
                    asLong(rawUsageBreakdown.get("outputTokens")),
                    asLong(rawUsageBreakdown.get("cacheReadTokens")),
                    asLong(rawUsageBreakdown.get("cacheWriteTokens")),
                    String.valueOf(rawUsageBreakdown.getOrDefault("inputBasis", "exclusive")));
        }
        GavioResponse response = buildResponse(request, completion.content(), completion.usage(), completion.modelVersion(),
                startedNanos, breakdown, "chat", completion.usageBasis())
                .withToolCalls(completion.toolCalls())
                .withFinishReason(completion.finishReason());
        if (completion.providerRequestId() != null) {
            response = response.withMetadata("providerRequestId", completion.providerRequestId());
        }
        if (completion.providerStatusCode() != null) {
            response = response.withMetadata("providerStatusCode", completion.providerStatusCode());
        }
        return response;
    }

    protected GavioResponse buildResponse(
            GavioRequest request,
            String content,
            TokenUsage usage,
            String modelVersion,
            long startedNanos) {
        return buildResponse(request, content, usage, modelVersion, startedNanos, null, "chat", "provider-reported");
    }

    protected GavioResponse buildResponse(
            GavioRequest request,
            String content,
            TokenUsage usage,
            String modelVersion,
            long startedNanos,
            PricingProvider.UsageBreakdown usageBreakdown,
            String operation,
            String usageBasis) {
        long latencyMs = (System.nanoTime() - startedNanos) / 1_000_000L;
        String mv = (modelVersion == null || modelVersion.isEmpty()) ? request.model() : modelVersion;
        PricingProvider.Assessment assessment = pricing.assess(
                mv, usageBreakdown == null ? new PricingProvider.UsageBreakdown(usage.promptTokens(), usage.completionTokens())
                        : usageBreakdown,
                providerName(), operation, null, request.model());
        double costUsd = assessment.amountUsd() != null && "USD".equals(assessment.currency())
                ? Double.parseDouble(assessment.amountUsd()) : pricing.estimate(request.model(), usage);
        Map<String, Object> assessmentData = new java.util.LinkedHashMap<>(assessment.toMap());
        if ("unknown".equals(usageBasis)) {
            assessmentData.put("status", "unknown");
            assessmentData.put("amount", null);
            assessmentData.put("amountUsd", null);
            assessmentData.put("reason", "provider-usage-unavailable");
        } else if ("estimated-from-text".equals(usageBasis) && !"free".equals(assessment.status())) {
            assessmentData.put("estimatedAmount", assessment.amount());
            assessmentData.put("status", "unknown");
            assessmentData.put("amount", null);
            assessmentData.put("amountUsd", null);
            assessmentData.put("reason", "final-provider-usage-unavailable");
        }
        return GavioResponse.builder()
                .traceId(request.traceId())
                .content(content)
                .model(request.model())
                .provider(providerName())
                .modelVersion(mv)
                .usage(usage)
                .costUsd(costUsd)
                .latencyMs(latencyMs)
                .metadata("gavioCostAssessment", assessmentData)
                .metadata("usageBasis", usageBasis)
                .build();
    }

    private static long asLong(Object value) {
        return value instanceof Number number ? number.longValue() : 0L;
    }
}
