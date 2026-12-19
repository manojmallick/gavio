package io.gavio.prompts;

import java.util.LinkedHashMap;
import java.util.Map;

/** A versioned classifier policy with known-good and known-bad calibration examples. */
public record ClassifierRubric(
        String id,
        String version,
        String criteria,
        ClassifierRubricCalibrationSet calibrationSet,
        double confidenceThreshold,
        String onLowConfidence,
        String onUnavailable,
        String onEscalationExhausted) {

    public static final String SCHEMA_VERSION = "gavio.classifier-rubric.v1";

    public ClassifierRubric {
        if (id == null || id.isBlank()) {
            throw new IllegalArgumentException("classifier rubric id must not be empty");
        }
        if (version == null || version.isBlank()) {
            throw new IllegalArgumentException("classifier rubric version must not be empty");
        }
        if (calibrationSet == null) {
            throw new IllegalArgumentException("classifier rubric calibrationSet is required");
        }
        new ClassifierJudgeConfig(
                criteria,
                confidenceThreshold,
                onLowConfidence,
                onUnavailable,
                onEscalationExhausted,
                version,
                id);
    }

    public ClassifierRubric(
            String id, String version, String criteria, ClassifierRubricCalibrationSet calibrationSet) {
        this(id, version, criteria, calibrationSet, 0.8, "fail", "fail", "fail");
    }

    public ClassifierJudgeConfig judgeConfig() {
        return new ClassifierJudgeConfig(
                criteria,
                confidenceThreshold,
                onLowConfidence,
                onUnavailable,
                onEscalationExhausted,
                version,
                id);
    }

    @SuppressWarnings("unchecked")
    public static ClassifierRubric fromMap(Map<String, Object> data) {
        if (!SCHEMA_VERSION.equals(data.get("schemaVersion"))) {
            throw new IllegalArgumentException("unsupported classifier rubric schema version");
        }
        if (!(data.get("id") instanceof String id)
                || !(data.get("version") instanceof String version)
                || !(data.get("criteria") instanceof String criteria)) {
            throw new IllegalArgumentException("classifier rubric requires string id, version, and criteria");
        }
        Object rawCalibrationSet = data.get("calibrationSet");
        if (!(rawCalibrationSet instanceof Map<?, ?> map)) {
            throw new IllegalArgumentException("classifier rubric calibrationSet must be an object");
        }
        Object rawThreshold = data.getOrDefault("confidenceThreshold", 0.8);
        if (!(rawThreshold instanceof Number threshold)) {
            throw new IllegalArgumentException("classifier rubric confidenceThreshold must be a number");
        }
        return new ClassifierRubric(
                id,
                version,
                criteria,
                ClassifierRubricCalibrationSet.fromMap((Map<String, Object>) map),
                threshold.doubleValue(),
                String.valueOf(data.getOrDefault("onLowConfidence", "fail")),
                String.valueOf(data.getOrDefault("onUnavailable", "fail")),
                String.valueOf(data.getOrDefault("onEscalationExhausted", "fail")));
    }

    public Map<String, Object> toMap() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("schemaVersion", SCHEMA_VERSION);
        out.put("id", id);
        out.put("version", version);
        out.put("criteria", criteria);
        out.put("confidenceThreshold", confidenceThreshold);
        out.put("onLowConfidence", onLowConfidence);
        out.put("onUnavailable", onUnavailable);
        out.put("onEscalationExhausted", onEscalationExhausted);
        out.put("calibrationSet", calibrationSet.toMap());
        return out;
    }
}
