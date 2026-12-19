package io.gavio.prompts;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Metadata-only pairwise comparison stored on an eval case. */
public record PairwiseJudgeResult(
        String candidateVersion,
        String baselineVersion,
        String winner,
        String candidateOrder,
        boolean passed,
        String availability,
        int attempts,
        String adapter,
        List<String> flags) {

    public static final String SCHEMA_VERSION = "gavio.pairwise-judge-result.v1";

    public PairwiseJudgeResult {
        flags = List.copyOf(flags == null ? List.of() : flags);
    }

    public Map<String, Object> toMap() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("schemaVersion", SCHEMA_VERSION);
        out.put("candidateVersion", candidateVersion);
        out.put("baselineVersion", baselineVersion);
        out.put("winner", winner);
        out.put("candidateOrder", candidateOrder);
        out.put("passed", passed);
        out.put("availability", availability);
        out.put("attempts", attempts);
        out.put("adapter", adapter);
        out.put("flags", flags);
        return out;
    }
}
