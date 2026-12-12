package io.gavio.prompts;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/** Versioned labeled examples owned by one classifier rubric. */
public record ClassifierRubricCalibrationSet(String id, String version, List<ClassifierRubricCalibrationCase> cases) {

    public ClassifierRubricCalibrationSet {
        if (id == null || id.isBlank()) {
            throw new IllegalArgumentException("rubric calibration set id must not be empty");
        }
        if (version == null || version.isBlank()) {
            throw new IllegalArgumentException("rubric calibration set version must not be empty");
        }
        cases = List.copyOf(cases == null ? List.of() : cases);
        if (cases.isEmpty()) {
            throw new IllegalArgumentException("rubric calibration set must contain calibration cases");
        }
        Set<String> ids = new HashSet<>();
        Set<String> labels = new HashSet<>();
        for (ClassifierRubricCalibrationCase calibrationCase : cases) {
            if (!ids.add(calibrationCase.id())) {
                throw new IllegalArgumentException("rubric calibration case IDs must be unique");
            }
            labels.add(calibrationCase.expectedLabel());
        }
        if (!labels.containsAll(Set.of("pass", "fail"))) {
            throw new IllegalArgumentException("rubric calibration set must include expected pass and fail cases");
        }
    }

    @SuppressWarnings("unchecked")
    public static ClassifierRubricCalibrationSet fromMap(Map<String, Object> data) {
        if (!(data.get("id") instanceof String id)
                || !(data.get("version") instanceof String version)
                || !(data.get("cases") instanceof List<?> rawCases)) {
            throw new IllegalArgumentException("rubric calibration set requires id, version, and cases");
        }
        List<ClassifierRubricCalibrationCase> cases = new ArrayList<>();
        for (Object raw : rawCases) {
            if (!(raw instanceof Map<?, ?> caseData)) {
                throw new IllegalArgumentException("rubric calibration set cases must contain objects");
            }
            cases.add(ClassifierRubricCalibrationCase.fromMap((Map<String, Object>) caseData));
        }
        return new ClassifierRubricCalibrationSet(
                id, version, cases);
    }

    public Map<String, Object> toMap() {
        List<Object> caseMaps = new ArrayList<>();
        for (ClassifierRubricCalibrationCase calibrationCase : cases) {
            caseMaps.add(calibrationCase.toMap());
        }
        return Map.of("id", id, "version", version, "cases", caseMaps);
    }
}
