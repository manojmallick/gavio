package io.gavio.prompts;

import java.util.LinkedHashMap;
import java.util.Map;

/** One batch verdict mapped back to the eval case that produced its request. */
public record ClassifierJudgeBatchResult(String caseId, ClassifierJudgeResponse response) {

    public ClassifierJudgeBatchResult {
        if (caseId == null || caseId.isBlank()) {
            throw new IllegalArgumentException("classifier batch result caseId must not be empty");
        }
        if (response == null) {
            throw new IllegalArgumentException("classifier batch result response is required");
        }
    }

    @SuppressWarnings("unchecked")
    public static ClassifierJudgeBatchResult fromMap(Map<String, Object> data) {
        Object rawCaseId = data.get("caseId");
        Object rawValue = data.get("response");
        if (!(rawCaseId instanceof String caseId) || caseId.isBlank() || !(rawValue instanceof Map<?, ?>)) {
            throw new IllegalArgumentException("classifier batch result requires caseId and response");
        }
        Map<String, Object> rawResponse = (Map<String, Object>) rawValue;
        return new ClassifierJudgeBatchResult(caseId, ClassifierJudgeResponse.fromMap(rawResponse));
    }

    public Map<String, Object> toMap() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("caseId", caseId);
        out.put("response", response.toMap());
        return out;
    }
}
