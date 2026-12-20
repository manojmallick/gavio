package io.gavio.prompts;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.ExecutionException;

/** Ordered criteria adapters with unavailable-backend fallback. */
public final class CriteriaJudge {

    private final List<CriteriaJudgeAdapter> adapters;

    public CriteriaJudge(List<CriteriaJudgeAdapter> adapters) {
        this.adapters = adapters == null ? List.of() : List.copyOf(adapters);
        for (CriteriaJudgeAdapter adapter : this.adapters) {
            if (adapter.name() == null || adapter.name().isBlank()) {
                throw new IllegalArgumentException("criteria judge adapters require a non-empty name");
            }
        }
    }

    public CriteriaJudge(CriteriaJudgeAdapter primary, List<CriteriaJudgeAdapter> fallbacks) {
        List<CriteriaJudgeAdapter> ordered = new ArrayList<>();
        if (primary != null) {
            ordered.add(primary);
        }
        if (fallbacks != null) {
            ordered.addAll(fallbacks);
        }
        this.adapters = List.copyOf(ordered);
        for (CriteriaJudgeAdapter adapter : this.adapters) {
            if (adapter.name() == null || adapter.name().isBlank()) {
                throw new IllegalArgumentException("criteria judge adapters require a non-empty name");
            }
        }
    }

    public CompletableFuture<CriteriaJudgeResult> evaluate(
            CriteriaJudgeRequest request, CriteriaJudgeConfig config) {
        return attempt(0, 0, false, request, config);
    }

    private CompletableFuture<CriteriaJudgeResult> attempt(
            int index,
            int attempts,
            boolean hadUnavailable,
            CriteriaJudgeRequest request,
            CriteriaJudgeConfig config) {
        if (index >= adapters.size()) {
            List<CriteriaJudgeOutcome> unavailable = new ArrayList<>();
            for (CriteriaJudgeCriterion criterion : config.criteria()) {
                unavailable.add(new CriteriaJudgeOutcome(
                        criterion.id(), "unavailable", "Judge backend unavailable"));
            }
            return CompletableFuture.completedFuture(new CriteriaJudgeResult(
                    unavailable,
                    false,
                    "unavailable",
                    attempts,
                    null,
                    List.of("judge_unavailable")));
        }

        CriteriaJudgeAdapter adapter = adapters.get(index);
        CompletableFuture<CriteriaJudgeResponse> call;
        try {
            call = adapter.judge(request);
        } catch (Throwable error) {
            return handleFailure(error, index, attempts + 1, hadUnavailable, request, config);
        }
        if (call == null) {
            return CompletableFuture.failedFuture(
                    new IllegalStateException("criteria judge adapter returned a null future"));
        }

        return call.handle((response, error) -> new Outcome(response, error)).thenCompose(outcome -> {
            if (outcome.error() != null) {
                return handleFailure(outcome.error(), index, attempts + 1, hadUnavailable, request, config);
            }
            if (outcome.response() == null) {
                return CompletableFuture.failedFuture(
                        new IllegalStateException("criteria judge adapter returned null"));
            }
            CriteriaJudgeResponse response = outcome.response();
            Map<String, CriteriaJudgeVerdict> byId = new HashMap<>();
            for (CriteriaJudgeVerdict verdict : response.results()) {
                byId.put(verdict.criterionId(), verdict);
            }
            List<String> expectedIds = config.criteria().stream().map(CriteriaJudgeCriterion::id).toList();
            if (byId.size() != expectedIds.size() || !byId.keySet().equals(new HashSet<>(expectedIds))) {
                return CompletableFuture.failedFuture(new IllegalArgumentException(
                        "criteria judge response must include each requested criterion exactly once"));
            }
            List<CriteriaJudgeOutcome> results = new ArrayList<>();
            List<String> sourceContent = new ArrayList<>();
            for (CriteriaJudgeCriterion criterion : config.criteria()) {
                sourceContent.add(criterion.text());
            }
            for (var message : request.messages()) {
                sourceContent.add(message.content());
            }
            sourceContent.add(request.response());
            addTaskRecordText(request.taskRecord(), sourceContent);
            sourceContent.removeIf(value -> value == null || value.isEmpty());
            sourceContent.sort((left, right) -> Integer.compare(right.length(), left.length()));
            for (String id : expectedIds) {
                CriteriaJudgeVerdict verdict = byId.get(id);
                results.add(new CriteriaJudgeOutcome(
                        id,
                        verdict.verdict(),
                        sanitizeReason(verdict.reason(), sourceContent)));
            }
            boolean passed = results.stream().allMatch(CriteriaJudgeOutcome::passed);
            return CompletableFuture.completedFuture(new CriteriaJudgeResult(
                    results,
                    passed,
                    "available",
                    attempts + 1,
                    adapter.name(),
                    hadUnavailable ? List.of("judge_unavailable") : List.of()));
        });
    }

    private CompletableFuture<CriteriaJudgeResult> handleFailure(
            Throwable error,
            int index,
            int attempts,
            boolean hadUnavailable,
            CriteriaJudgeRequest request,
            CriteriaJudgeConfig config) {
        Throwable cause = unwrap(error);
        if (cause instanceof JudgeUnavailableException) {
            return attempt(index + 1, attempts, true, request, config);
        }
        return CompletableFuture.failedFuture(cause);
    }

    private static Throwable unwrap(Throwable error) {
        Throwable cause = error;
        while ((cause instanceof CompletionException || cause instanceof ExecutionException)
                && cause.getCause() != null) {
            cause = cause.getCause();
        }
        return cause;
    }

    private static String sanitizeReason(String reason, List<String> sourceContent) {
        String safe = reason;
        for (String content : sourceContent) {
            safe = safe.replace(content, "[redacted]");
        }
        return safe;
    }

    private static void addTaskRecordText(Object value, List<String> target) {
        if (value instanceof String text) {
            if (!text.isEmpty()) target.add(text);
        } else if (value instanceof Map<?, ?> map) {
            for (Map.Entry<?, ?> entry : map.entrySet()) {
                addTaskRecordText(entry.getKey(), target);
                addTaskRecordText(entry.getValue(), target);
            }
        } else if (value instanceof Iterable<?> values) {
            for (Object item : values) {
                addTaskRecordText(item, target);
            }
        }
    }

    private record Outcome(CriteriaJudgeResponse response, Throwable error) {}
}
