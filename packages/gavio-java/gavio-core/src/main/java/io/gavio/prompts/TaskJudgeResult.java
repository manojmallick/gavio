package io.gavio.prompts;

import java.util.LinkedHashMap;
import java.util.Map;

/** Metadata-safe task-level judge result linked to its root task record. */
public record TaskJudgeResult(
        String taskRecordRootRunId,
        boolean passed,
        CriteriaJudgeResult criteriaJudge,
        String reason) {

    public static final String SCHEMA_VERSION = "gavio.task-judge-result.v1";

    public static TaskJudgeResult judged(String rootRunId, CriteriaJudgeResult result) {
        return new TaskJudgeResult(rootRunId, result.passed(), result, null);
    }

    public static TaskJudgeResult failed(String reason) {
        return new TaskJudgeResult(null, false, null, reason);
    }

    public Map<String, Object> toMap() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("schemaVersion", SCHEMA_VERSION);
        out.put("taskRecordRootRunId", taskRecordRootRunId);
        out.put("passed", passed);
        if (criteriaJudge != null) {
            out.put("criteriaJudge", criteriaJudge.toMap());
        }
        if (reason != null) {
            out.put("reason", reason);
        }
        return out;
    }
}
