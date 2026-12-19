package io.gavio.prompts;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Metadata-only outcome for one calibration case. */
public record ClassifierRubricCalibrationCaseResult(
        String id,
        String expectedLabel,
        String actualLabel,
        Double confidence,
        String availability,
        boolean passed,
        List<String> flags) {

    public ClassifierRubricCalibrationCaseResult {
        flags = List.copyOf(flags == null ? List.of() : flags);
    }

    public Map<String, Object> toMap() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("id", id);
        out.put("expectedLabel", expectedLabel);
        out.put("actualLabel", actualLabel);
        out.put("confidence", confidence);
        out.put("availability", availability);
        out.put("passed", passed);
        out.put("flags", flags);
        return out;
    }
}
