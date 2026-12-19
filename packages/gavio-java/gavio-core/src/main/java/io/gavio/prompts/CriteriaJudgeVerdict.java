package io.gavio.prompts;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.regex.Pattern;

/** One criteria adapter verdict. */
public record CriteriaJudgeVerdict(String criterionId, String verdict, String reason) {

    private static final Pattern ID = Pattern.compile("[A-Za-z0-9][A-Za-z0-9._:-]{0,127}");
    public static final int MAX_REASON_LENGTH = 240;

    public CriteriaJudgeVerdict {
        if (criterionId == null || !ID.matcher(criterionId).matches()) {
            throw new IllegalArgumentException("criterionId must be 1-128 identifier characters");
        }
        if (!"pass".equals(verdict) && !"fail".equals(verdict)) {
            throw new IllegalArgumentException("criterion verdict must be pass or fail");
        }
        if (reason == null || reason.isBlank()) {
            throw new IllegalArgumentException("criterion reason must not be empty");
        }
        if (reason.codePointCount(0, reason.length()) > MAX_REASON_LENGTH) {
            throw new IllegalArgumentException("criterion reason must be at most 240 characters");
        }
        if (reason.codePoints().anyMatch(codePoint ->
                (codePoint < 0x20 && codePoint != '\t' && codePoint != '\n' && codePoint != '\r')
                        || (codePoint >= 0x7f && codePoint <= 0x9f))) {
            throw new IllegalArgumentException("criterion reason contains an invalid control character");
        }
    }

    public boolean passed() {
        return "pass".equals(verdict);
    }

    public static CriteriaJudgeVerdict fromMap(Map<String, Object> data) {
        if (!(data.get("criterionId") instanceof String criterionId)
                || !(data.get("verdict") instanceof String verdict)
                || !(data.get("reason") instanceof String reason)) {
            throw new IllegalArgumentException("criterion result requires string criterionId, verdict, and reason");
        }
        return new CriteriaJudgeVerdict(
                criterionId,
                verdict,
                reason);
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
