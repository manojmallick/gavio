package io.gavio.prompts;

import java.util.concurrent.CompletableFuture;

/** Adapter contract for a criteria-based judge backend. */
public interface CriteriaJudgeAdapter {

    String name();

    CompletableFuture<CriteriaJudgeResponse> judge(CriteriaJudgeRequest request);
}
