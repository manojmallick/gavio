package io.gavio.prompts;

import java.util.concurrent.CompletableFuture;

/** Adapter contract for pairwise judge backends. */
public interface PairwiseJudgeAdapter {

    String name();

    CompletableFuture<PairwiseJudgeResponse> judge(PairwiseJudgeRequest request);
}
