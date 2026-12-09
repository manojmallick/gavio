package io.gavio.prompts;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Versioned response envelope returned by a batch judge adapter. */
public record ClassifierJudgeBatchResponse(List<ClassifierJudgeBatchResult> results) {

    public static final String SCHEMA_VERSION = "gavio.classifier-judge-batch-response.v1";

    public ClassifierJudgeBatchResponse {
        results = List.copyOf(results);
    }

    @SuppressWarnings("unchecked")
    public static ClassifierJudgeBatchResponse fromMap(Map<String, Object> data) {
        Object version = data.get("schemaVersion");
        if (!SCHEMA_VERSION.equals(version)) {
            throw new IllegalArgumentException("unsupported classifier batch response schema: " + version);
        }
        Object rawResults = data.get("results");
        if (!(rawResults instanceof List<?> values)) {
            throw new IllegalArgumentException("classifier batch response results must be an array");
        }
        List<ClassifierJudgeBatchResult> results = new ArrayList<>();
        for (Object value : values) {
            if (!(value instanceof Map<?, ?> item)) {
                throw new IllegalArgumentException("classifier batch result must be an object");
            }
            results.add(ClassifierJudgeBatchResult.fromMap((Map<String, Object>) item));
        }
        return new ClassifierJudgeBatchResponse(results);
    }

    public Map<String, Object> toMap() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("schemaVersion", SCHEMA_VERSION);
        out.put("results", results.stream().map(ClassifierJudgeBatchResult::toMap).toList());
        return out;
    }
}
