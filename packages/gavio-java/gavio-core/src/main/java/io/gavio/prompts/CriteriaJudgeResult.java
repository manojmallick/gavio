package io.gavio.prompts;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Metadata-only per-criterion result stored on an eval case. */
public record CriteriaJudgeResult(
        List<CriteriaJudgeOutcome> results,
        boolean passed,
        String availability,
        int attempts,
        String adapter,
        List<String> flags) {

    public static final String SCHEMA_VERSION = "gavio.criteria-judge-result.v1";

    public CriteriaJudgeResult {
        results = List.copyOf(results);
        flags = List.copyOf(flags);
    }

    public Map<String, Object> toMap() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("schemaVersion", SCHEMA_VERSION);
        List<Object> resultMaps = new ArrayList<>();
        for (CriteriaJudgeOutcome result : results) {
            resultMaps.add(result.toMap());
        }
        out.put("results", resultMaps);
        out.put("passed", passed);
        out.put("availability", availability);
        out.put("attempts", attempts);
        out.put("adapter", adapter);
        out.put("flags", flags);
        return out;
    }
}
