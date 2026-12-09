package io.gavio.prompts;

import java.util.LinkedHashMap;
import java.util.Map;

/** Preference returned by a pairwise judge adapter. */
public record PairwiseJudgeResponse(String preference) {

    public static final String SCHEMA_VERSION = "gavio.pairwise-judge-response.v1";

    public PairwiseJudgeResponse {
        if (!"first".equals(preference) && !"second".equals(preference) && !"tie".equals(preference)) {
            throw new IllegalArgumentException("pairwise preference must be first, second, or tie");
        }
    }

    public static PairwiseJudgeResponse fromMap(Map<String, Object> data) {
        if (!SCHEMA_VERSION.equals(data.get("schemaVersion"))) {
            throw new IllegalArgumentException("unsupported pairwise judge response schema: " + data.get("schemaVersion"));
        }
        return new PairwiseJudgeResponse(String.valueOf(data.get("preference")));
    }

    public Map<String, Object> toMap() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("schemaVersion", SCHEMA_VERSION);
        out.put("preference", preference);
        return out;
    }
}
