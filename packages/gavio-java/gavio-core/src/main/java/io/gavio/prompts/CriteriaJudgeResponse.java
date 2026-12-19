package io.gavio.prompts;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/** Versioned criteria results returned by a judge adapter. */
public record CriteriaJudgeResponse(List<CriteriaJudgeVerdict> results) {

    public static final String SCHEMA_VERSION = "gavio.criteria-judge-response.v1";

    public CriteriaJudgeResponse {
        results = List.copyOf(results == null ? List.of() : results);
        Set<String> ids = new HashSet<>();
        for (CriteriaJudgeVerdict item : results) {
            if (!ids.add(item.criterionId())) {
                throw new IllegalArgumentException("criteria judge response contains duplicate criterion ids");
            }
        }
    }

    @SuppressWarnings("unchecked")
    public static CriteriaJudgeResponse fromMap(Map<String, Object> data) {
        if (!SCHEMA_VERSION.equals(data.get("schemaVersion"))) {
            throw new IllegalArgumentException("unsupported criteria judge response schema: " + data.get("schemaVersion"));
        }
        if (!(data.get("results") instanceof List<?> list)) {
            throw new IllegalArgumentException("criteria judge response results must be a list");
        }
        List<CriteriaJudgeVerdict> results = new ArrayList<>();
        for (Object item : list) {
            if (!(item instanceof Map<?, ?> map)) {
                throw new IllegalArgumentException("criteria judge response results must contain objects");
            }
            results.add(CriteriaJudgeVerdict.fromMap((Map<String, Object>) map));
        }
        return new CriteriaJudgeResponse(results);
    }

    public Map<String, Object> toMap() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("schemaVersion", SCHEMA_VERSION);
        List<Object> resultMaps = new ArrayList<>();
        for (CriteriaJudgeVerdict result : results) {
            Map<String, Object> verdict = new LinkedHashMap<>();
            verdict.put("criterionId", result.criterionId());
            verdict.put("verdict", result.verdict());
            verdict.put("reason", result.reason());
            resultMaps.add(verdict);
        }
        out.put("results", resultMaps);
        return out;
    }
}
