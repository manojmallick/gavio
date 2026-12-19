package io.gavio.prompts;

import java.util.LinkedHashMap;
import java.util.Map;

/** Per-case classifier policy. Criteria are sent to the adapter and never included in reports. */
public record ClassifierJudgeConfig(
        String criteria,
        double confidenceThreshold,
        String onLowConfidence,
        String onUnavailable,
        String onEscalationExhausted,
        String rubricVersion,
        String rubricId) {

    public ClassifierJudgeConfig {
        if (criteria == null || criteria.isBlank()) {
            throw new IllegalArgumentException("classifier judge criteria must not be empty");
        }
        if (!Double.isFinite(confidenceThreshold) || confidenceThreshold < 0 || confidenceThreshold > 1) {
            throw new IllegalArgumentException("classifier confidenceThreshold must be between 0 and 1");
        }
        if (!oneOf(onLowConfidence, "escalate", "fail", "pass_with_flag")) {
            throw new IllegalArgumentException("onLowConfidence must be escalate, fail, or pass_with_flag");
        }
        if (!oneOf(onUnavailable, "fail", "pass_with_flag")) {
            throw new IllegalArgumentException("onUnavailable must be fail or pass_with_flag");
        }
        if (!oneOf(onEscalationExhausted, "fail", "pass_with_flag")) {
            throw new IllegalArgumentException("onEscalationExhausted must be fail or pass_with_flag");
        }
        if (rubricVersion != null && rubricVersion.isBlank()) {
            throw new IllegalArgumentException("rubricVersion must not be empty");
        }
        if (rubricId != null && rubricId.isBlank()) {
            throw new IllegalArgumentException("rubricId must not be empty");
        }
    }

    public ClassifierJudgeConfig(
            String criteria,
            double confidenceThreshold,
            String onLowConfidence,
            String onUnavailable,
            String onEscalationExhausted,
            String rubricVersion) {
        this(criteria, confidenceThreshold, onLowConfidence, onUnavailable, onEscalationExhausted, rubricVersion, null);
    }

    public ClassifierJudgeConfig(
            String criteria,
            double confidenceThreshold,
            String onLowConfidence,
            String onUnavailable,
            String onEscalationExhausted) {
        this(criteria, confidenceThreshold, onLowConfidence, onUnavailable, onEscalationExhausted, null, null);
    }

    public ClassifierJudgeConfig(String criteria) {
        this(criteria, 0.8, "fail", "fail", "fail", null, null);
    }

    public static ClassifierJudgeConfig fromMap(Map<String, Object> data) {
        Object type = data.getOrDefault("type", "classifier");
        if (!"classifier".equals(type)) {
            throw new IllegalArgumentException("only classifier judge cases are supported");
        }
        Object rawCriteria = data.get("criteria");
        if (!(rawCriteria instanceof String criteria)) {
            throw new IllegalArgumentException("classifier judge criteria must be a string");
        }
        Object rawRubricVersion = data.getOrDefault("rubricVersion", data.get("rubric_version"));
        if (rawRubricVersion != null && !(rawRubricVersion instanceof String)) {
            throw new IllegalArgumentException("rubricVersion must be a string");
        }
        Object rawRubricId = data.getOrDefault("rubricId", data.get("rubric_id"));
        if (rawRubricId != null && !(rawRubricId instanceof String)) {
            throw new IllegalArgumentException("rubricId must be a string");
        }
        return new ClassifierJudgeConfig(
                criteria,
                number(data.getOrDefault("confidenceThreshold", data.getOrDefault("confidence_threshold", 0.8))),
                string(data.getOrDefault("onLowConfidence", data.getOrDefault("on_low_confidence", "fail"))),
                string(data.getOrDefault("onUnavailable", data.getOrDefault("on_unavailable", "fail"))),
                string(data.getOrDefault(
                        "onEscalationExhausted", data.getOrDefault("on_escalation_exhausted", "fail"))),
                (String) rawRubricVersion,
                (String) rawRubricId);
    }

    public Map<String, Object> toMap() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("type", "classifier");
        out.put("criteria", criteria);
        out.put("confidenceThreshold", confidenceThreshold);
        out.put("onLowConfidence", onLowConfidence);
        out.put("onUnavailable", onUnavailable);
        out.put("onEscalationExhausted", onEscalationExhausted);
        if (rubricVersion != null) {
            out.put("rubricVersion", rubricVersion);
        }
        if (rubricId != null) {
            out.put("rubricId", rubricId);
        }
        return out;
    }

    private static boolean oneOf(String value, String... allowed) {
        if (value == null) {
            return false;
        }
        for (String item : allowed) {
            if (item.equals(value)) {
                return true;
            }
        }
        return false;
    }

    private static double number(Object value) {
        if (!(value instanceof Number number)) {
            throw new IllegalArgumentException("confidenceThreshold must be a number");
        }
        return number.doubleValue();
    }

    private static String string(Object value) {
        return value == null ? null : String.valueOf(value);
    }
}
