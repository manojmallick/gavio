package io.gavio.prompts;

import java.util.concurrent.CompletableFuture;

/** Receives completed classifier decisions for metadata-only audit storage. */
public interface ClassifierJudgeAuditSink {
    CompletableFuture<Void> recordJudgeVerdict(ClassifierJudgeAuditEntry entry);
}
