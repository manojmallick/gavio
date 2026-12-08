package io.gavio.prompts;

import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.ExecutionException;

/** Ordered classifier adapters with unavailable-backend fallback and confidence escalation. */
public final class ClassifierJudge {

    private final List<JudgeAdapter> adapters;

    public ClassifierJudge(List<JudgeAdapter> adapters) {
        this.adapters = adapters == null ? List.of() : List.copyOf(adapters);
        validateAdapterNames(this.adapters);
    }

    public ClassifierJudge(JudgeAdapter primary, List<JudgeAdapter> fallbacks) {
        java.util.ArrayList<JudgeAdapter> ordered = new java.util.ArrayList<>();
        if (primary != null) {
            ordered.add(primary);
        }
        if (fallbacks != null) {
            ordered.addAll(fallbacks);
        }
        this.adapters = List.copyOf(ordered);
        validateAdapterNames(this.adapters);
    }

    public CompletableFuture<ClassifierJudgeResult> evaluate(
            JudgeRequest request, ClassifierJudgeConfig config) {
        return attempt(0, 0, false, false, null, null, request, config);
    }

    private CompletableFuture<ClassifierJudgeResult> attempt(
            int index,
            int attempts,
            boolean escalated,
            boolean hadUnavailable,
            ClassifierJudgeResponse lastResponse,
            String lastAdapter,
            JudgeRequest request,
            ClassifierJudgeConfig config) {
        if (index >= adapters.size()) {
            if (lastResponse != null) {
                return CompletableFuture.completedFuture(lowConfidence(
                        lastResponse,
                        config,
                        config.onEscalationExhausted(),
                        attempts,
                        lastAdapter,
                        escalated,
                        hadUnavailable));
            }
            String action = config.onUnavailable();
            return CompletableFuture.completedFuture(new ClassifierJudgeResult(
                    null,
                    null,
                    config.confidenceThreshold(),
                    action,
                    "unavailable",
                    "pass_with_flag".equals(action),
                    attempts,
                    null,
                    escalated,
                    List.of("judge_unavailable")));
        }

        JudgeAdapter adapter = adapters.get(index);
        CompletableFuture<ClassifierJudgeResponse> call;
        try {
            call = adapter.judge(request);
        } catch (Throwable error) {
            return handleFailure(
                    error, index, attempts + 1, escalated, hadUnavailable, lastResponse, lastAdapter, request, config);
        }
        if (call == null) {
            return CompletableFuture.failedFuture(new IllegalStateException("judge adapter returned a null future"));
        }

        return call.handle((response, error) -> new Outcome(response, error)).thenCompose(outcome -> {
            if (outcome.error() != null) {
                return handleFailure(
                        outcome.error(),
                        index,
                        attempts + 1,
                        escalated,
                        hadUnavailable,
                        lastResponse,
                        lastAdapter,
                        request,
                        config);
            }
            if (outcome.response() == null) {
                return CompletableFuture.failedFuture(new IllegalStateException("judge adapter returned null"));
            }

            ClassifierJudgeResponse response = outcome.response();
            String name = adapter.name();
            int nextAttempts = attempts + 1;
            if (response.confidence() >= config.confidenceThreshold()) {
                return CompletableFuture.completedFuture(new ClassifierJudgeResult(
                        response.label(),
                        response.confidence(),
                        config.confidenceThreshold(),
                        escalated ? "escalate" : response.label(),
                        "available",
                        "pass".equals(response.label()),
                        nextAttempts,
                        name,
                        escalated,
                        hadUnavailable ? List.of("judge_unavailable") : List.of()));
            }

            if (!"escalate".equals(config.onLowConfidence())) {
                return CompletableFuture.completedFuture(lowConfidence(
                        response,
                        config,
                        config.onLowConfidence(),
                        nextAttempts,
                        name,
                        escalated,
                        hadUnavailable));
            }
            return attempt(index + 1, nextAttempts, true, hadUnavailable, response, name, request, config);
        });
    }

    private CompletableFuture<ClassifierJudgeResult> handleFailure(
            Throwable error,
            int index,
            int attempts,
            boolean escalated,
            boolean hadUnavailable,
            ClassifierJudgeResponse lastResponse,
            String lastAdapter,
            JudgeRequest request,
            ClassifierJudgeConfig config) {
        Throwable cause = unwrap(error);
        if (cause instanceof JudgeUnavailableException) {
            return attempt(index + 1, attempts, escalated, true, lastResponse, lastAdapter, request, config);
        }
        return CompletableFuture.failedFuture(cause);
    }

    private static ClassifierJudgeResult lowConfidence(
            ClassifierJudgeResponse response,
            ClassifierJudgeConfig config,
            String action,
            int attempts,
            String adapter,
            boolean escalated,
            boolean hadUnavailable) {
        return new ClassifierJudgeResult(
                response.label(),
                response.confidence(),
                config.confidenceThreshold(),
                action,
                "available",
                "pass_with_flag".equals(action),
                attempts,
                adapter,
                escalated,
                hadUnavailable ? List.of("low_confidence", "judge_unavailable") : List.of("low_confidence"));
    }

    private static Throwable unwrap(Throwable error) {
        Throwable current = error;
        while ((current instanceof CompletionException || current instanceof ExecutionException)
                && current.getCause() != null) {
            current = current.getCause();
        }
        return current;
    }

    private static void validateAdapterNames(List<JudgeAdapter> adapters) {
        for (JudgeAdapter adapter : adapters) {
            if (adapter.name() == null || adapter.name().isBlank()) {
                throw new IllegalArgumentException("judge adapters require a non-empty name");
            }
        }
    }

    private record Outcome(ClassifierJudgeResponse response, Throwable error) {}
}
