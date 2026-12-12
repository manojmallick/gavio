package io.gavio.prompts;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Metadata-only result of checking a rubric against its labeled calibration set. */
public record ClassifierRubricCalibrationReport(
        String rubricId,
        String rubricVersion,
        String calibrationSetId,
        String calibrationSetVersion,
        List<ClassifierRubricCalibrationCaseResult> cases) {

    public static final String SCHEMA_VERSION = "gavio.classifier-rubric-calibration-report.v1";

    public ClassifierRubricCalibrationReport {
        cases = List.copyOf(cases);
    }

    public int totalCases() {
        return cases.size();
    }

    public int passedCases() {
        return (int) cases.stream().filter(ClassifierRubricCalibrationCaseResult::passed).count();
    }

    public int failedCases() {
        return totalCases() - passedCases();
    }

    public boolean passed() {
        return failedCases() == 0;
    }

    public Map<String, Object> toMap() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("schemaVersion", SCHEMA_VERSION);
        out.put("rubricId", rubricId);
        out.put("rubricVersion", rubricVersion);
        out.put("calibrationSetId", calibrationSetId);
        out.put("calibrationSetVersion", calibrationSetVersion);
        out.put("totalCases", totalCases());
        out.put("passedCases", passedCases());
        out.put("failedCases", failedCases());
        out.put("passed", passed());
        List<Object> caseMaps = new ArrayList<>();
        for (ClassifierRubricCalibrationCaseResult calibrationCase : cases) {
            caseMaps.add(calibrationCase.toMap());
        }
        out.put("cases", caseMaps);
        return out;
    }
}
