package io.gavio.prompts;

import java.util.concurrent.CompletableFuture;

/** Adapter contract for a classifier judge backend. */
public interface JudgeAdapter {

    String name();

    CompletableFuture<ClassifierJudgeResponse> judge(JudgeRequest request);
}
