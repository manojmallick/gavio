package io.gavio.prompts;

import io.gavio.types.Message;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.function.BooleanSupplier;
import java.util.concurrent.ThreadLocalRandom;

/** Randomized pairwise comparison with ordered fallback for unavailable backends. */
public final class PairwiseJudge {

    private final List<PairwiseJudgeAdapter> adapters;
    private final BooleanSupplier randomOrder;

    public PairwiseJudge(List<PairwiseJudgeAdapter> adapters) {
        this(adapters, () -> ThreadLocalRandom.current().nextBoolean());
    }

    public PairwiseJudge(List<PairwiseJudgeAdapter> adapters, BooleanSupplier randomOrder) {
        this.adapters = adapters == null ? List.of() : List.copyOf(adapters);
        this.randomOrder = randomOrder == null ? () -> ThreadLocalRandom.current().nextBoolean() : randomOrder;
        for (PairwiseJudgeAdapter adapter : this.adapters) {
            if (adapter.name() == null || adapter.name().isBlank()) {
                throw new IllegalArgumentException("pairwise judge adapters require a non-empty name");
            }
        }
    }

    public PairwiseJudge(PairwiseJudgeAdapter primary, List<PairwiseJudgeAdapter> fallbacks) {
        this(ordered(primary, fallbacks));
    }

    private static List<PairwiseJudgeAdapter> ordered(
            PairwiseJudgeAdapter primary, List<PairwiseJudgeAdapter> fallbacks) {
        List<PairwiseJudgeAdapter> ordered = new ArrayList<>();
        if (primary != null) ordered.add(primary);
        if (fallbacks != null) ordered.addAll(fallbacks);
        return ordered;
    }

    public CompletableFuture<PairwiseJudgeResult> evaluate(
            String caseId,
            String templateId,
            List<Message> messages,
            PairwiseJudgeConfig config,
            String candidateResponse,
            String baselineResponse,
            String candidateVersion,
            String baselineVersion) {
        String candidateOrder = randomOrder.getAsBoolean() ? "first" : "second";
        PairwiseJudgeRequest request = new PairwiseJudgeRequest(
                caseId,
                templateId,
                messages,
                config.criteria(),
                "first".equals(candidateOrder) ? candidateResponse : baselineResponse,
                "first".equals(candidateOrder) ? baselineResponse : candidateResponse);
        return attempt(0, request, candidateOrder, candidateVersion, baselineVersion);
    }

    private CompletableFuture<PairwiseJudgeResult> attempt(
            int index,
            PairwiseJudgeRequest request,
            String candidateOrder,
            String candidateVersion,
            String baselineVersion) {
        if (index >= adapters.size()) {
            return CompletableFuture.completedFuture(new PairwiseJudgeResult(
                    candidateVersion,
                    baselineVersion,
                    null,
                    candidateOrder,
                    false,
                    "unavailable",
                    adapters.size(),
                    null,
                    List.of("judge_unavailable")));
        }
        PairwiseJudgeAdapter adapter = adapters.get(index);
        CompletableFuture<PairwiseJudgeResponse> call;
        try {
            call = adapter.judge(request);
        } catch (Throwable error) {
            return handleFailure(error, index, request, candidateOrder, candidateVersion, baselineVersion);
        }
        if (call == null) {
            return CompletableFuture.failedFuture(
                    new IllegalStateException("pairwise judge adapter returned a null future"));
        }
        return call.handle((response, error) -> new Outcome(response, error)).thenCompose(outcome -> {
            if (outcome.error() != null) {
                return handleFailure(
                        outcome.error(), index, request, candidateOrder, candidateVersion, baselineVersion);
            }
            if (outcome.response() == null) {
                return CompletableFuture.failedFuture(
                        new IllegalStateException("pairwise judge adapter returned null"));
            }
            String winner = resolveWinner(outcome.response().preference(), candidateOrder);
            boolean passed = "candidate".equals(winner) || "tie".equals(winner);
            return CompletableFuture.completedFuture(new PairwiseJudgeResult(
                    candidateVersion,
                    baselineVersion,
                    winner,
                    candidateOrder,
                    passed,
                    "available",
                    index + 1,
                    adapter.name(),
                    index > 0 ? List.of("judge_unavailable") : List.of()));
        });
    }

    private CompletableFuture<PairwiseJudgeResult> handleFailure(
            Throwable error,
            int index,
            PairwiseJudgeRequest request,
            String candidateOrder,
            String candidateVersion,
            String baselineVersion) {
        Throwable cause = unwrap(error);
        if (cause instanceof JudgeUnavailableException) {
            return attempt(index + 1, request, candidateOrder, candidateVersion, baselineVersion);
        }
        return CompletableFuture.failedFuture(cause);
    }

    public static String resolveWinner(String preference, String candidateOrder) {
        if ("tie".equals(preference)) return "tie";
        return preference.equals(candidateOrder) ? "candidate" : "baseline";
    }

    private static Throwable unwrap(Throwable error) {
        Throwable cause = error;
        while (cause instanceof CompletionException && cause.getCause() != null) {
            cause = cause.getCause();
        }
        return cause;
    }

    private record Outcome(PairwiseJudgeResponse response, Throwable error) {
    }
}
