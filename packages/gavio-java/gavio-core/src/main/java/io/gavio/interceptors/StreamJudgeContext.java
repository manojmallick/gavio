package io.gavio.interceptors;

import java.util.Map;

/** Per-call state supplied to an incremental streaming hook. */
public record StreamJudgeContext(
        String rawText,
        String outputText,
        int chunkIndex,
        Map<String, Object> state,
        boolean finalChunk) {
}
