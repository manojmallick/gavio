package io.gavio.prompts;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Metadata-only classifier decision stored on an eval case result. */
public record ClassifierJudgeResult(
        String label,
        Double confidence,
        double confidenceThreshold,
        String action,
        String availability,
        boolean passed,
        int attempts,
        String adapter,
        boolean escalated,
        List<String> flags) {

    public static final String SCHEMA_VERSION = "gavio.classifier-judge-result.v1";

    public ClassifierJudgeResult {
        flags = List.copyOf(flags);
    }

    public Map<String, Object> toMap() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("schemaVersion", SCHEMA_VERSION);
        out.put("label", label);
        out.put("confidence", confidence);
        out.put("confidenceThreshold", confidenceThreshold);
        out.put("action", action);
        out.put("availability", availability);
        out.put("passed", passed);
        out.put("attempts", attempts);
        out.put("adapter", adapter);
        out.put("escalated", escalated);
        out.put("flags", flags);
        return out;
    }
}
