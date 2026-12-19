package io.gavio.prompts;

import java.util.LinkedHashMap;
import java.util.Map;

/** Report-safe criterion verdict, including backend unavailability. */
public record CriteriaJudgeOutcome(String criterionId, String verdict, String reason) {

    public CriteriaJudgeOutcome {
        if (criterionId == null || criterionId.isBlank()) {
            throw new IllegalArgumentException("criterion result criterionId must not be empty");
        }
        if (!"pass".equals(verdict) && !"fail".equals(verdict) && !"unavailable".equals(verdict)) {
            throw new IllegalArgumentException("criterion result verdict must be pass, fail, or unavailable");
        }
        if (reason == null || reason.isBlank() || reason.codePointCount(0, reason.length()) > 240) {
            throw new IllegalArgumentException("criterion result reason must be 1-240 characters");
        }
    }

    public boolean passed() {
        return "pass".equals(verdict);
    }

    public Map<String, Object> toMap() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("criterionId", criterionId);
        out.put("verdict", verdict);
        out.put("passed", passed());
        out.put("reason", reason);
        return out;
    }
}
