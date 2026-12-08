package io.gavio.prompts;

import java.util.LinkedHashMap;
import java.util.Map;

/** Versioned, fixed-answer-space classifier response returned by a judge adapter. */
public record ClassifierJudgeResponse(String label, double confidence) {

    public static final String SCHEMA_VERSION = "gavio.classifier-judge-response.v1";

    public ClassifierJudgeResponse {
        if (!"pass".equals(label) && !"fail".equals(label)) {
            throw new IllegalArgumentException("classifier judge label must be pass or fail");
        }
        if (!Double.isFinite(confidence) || confidence < 0 || confidence > 1) {
            throw new IllegalArgumentException("classifier confidence must be between 0 and 1");
        }
    }

    public static ClassifierJudgeResponse fromMap(Map<String, Object> data) {
        Object version = data.get("schemaVersion");
        if (!SCHEMA_VERSION.equals(version)) {
            throw new IllegalArgumentException("unsupported classifier judge response schema: " + version);
        }
        Object confidence = data.get("confidence");
        if (!(confidence instanceof Number number)) {
            throw new IllegalArgumentException("classifier confidence must be a number");
        }
        return new ClassifierJudgeResponse(String.valueOf(data.get("label")), number.doubleValue());
    }

    public Map<String, Object> toMap() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("schemaVersion", SCHEMA_VERSION);
        out.put("label", label);
        out.put("confidence", confidence);
        return out;
    }
}
