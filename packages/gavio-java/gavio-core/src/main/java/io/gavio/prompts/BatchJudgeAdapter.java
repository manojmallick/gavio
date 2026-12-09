package io.gavio.prompts;

import java.util.List;
import java.util.concurrent.CompletableFuture;

/** Optional adapter contract for classifying multiple cases in one provider call. */
public interface BatchJudgeAdapter extends ClassifierJudgeAdapter {

    CompletableFuture<ClassifierJudgeBatchResponse> judgeBatch(List<JudgeRequest> requests);
}
