package io.gavio.prompts;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Per-prompt-version eval gate result. */
public record PromptVersionGate(
        String promptId,
        String promptVersion,
        String suiteId,
        boolean passed,
        double score,
        int totalCases,
        int passedCases,
        List<String> failedCases,
        List<String> reasons,
        Double baselineScore,
        Double failUnder,
        double maxRegression,
        Double scoreDelta,
        Integer taskJudgeCount,
        Integer taskSuccessCount,
        Double taskSuccessRate) {

    public PromptVersionGate {
        failedCases = List.copyOf(failedCases);
        reasons = List.copyOf(reasons);
    }

    public PromptVersionGate(
            String promptId,
            String promptVersion,
            String suiteId,
            boolean passed,
            double score,
            int totalCases,
            int passedCases,
            List<String> failedCases,
            List<String> reasons,
            Double baselineScore,
            Double failUnder,
            double maxRegression,
            Double scoreDelta) {
        this(promptId, promptVersion, suiteId, passed, score, totalCases, passedCases,
                failedCases, reasons, baselineScore, failUnder, maxRegression, scoreDelta,
                null, null, null);
    }

    public Map<String, Object> toMap() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("promptId", promptId);
        out.put("promptVersion", promptVersion);
        out.put("suiteId", suiteId);
        out.put("passed", passed);
        out.put("score", score);
        out.put("totalCases", totalCases);
        out.put("passedCases", passedCases);
        out.put("failedCases", failedCases);
        out.put("reasons", reasons);
        out.put("baselineScore", baselineScore);
        out.put("failUnder", failUnder);
        out.put("maxRegression", maxRegression);
        out.put("scoreDelta", scoreDelta);
        if (taskJudgeCount != null) {
            out.put("taskJudgeCount", taskJudgeCount);
            out.put("taskSuccessCount", taskSuccessCount);
            out.put("taskSuccessRate", taskSuccessRate);
        }
        return out;
    }
}
