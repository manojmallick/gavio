package io.gavio.prompts;

import java.util.LinkedHashMap;
import java.util.Map;

/** Hash references and metadata only; prompt and response content are never retained. */
public record ClassifierJudgeAuditEntry(
        String caseId,
        String rubricId,
        String rubricVersion,
        String promptHash,
        String responseHash,
        ClassifierJudgeResult result) {

    public static final String SCHEMA_VERSION = "gavio.classifier-judge-audit.v1";

    public Map<String, Object> toMap() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("schemaVersion", SCHEMA_VERSION);
        out.put("caseId", caseId);
        out.put("rubricId", rubricId);
        out.put("rubricVersion", rubricVersion);
        out.put("result", result.toMap());
        return out;
    }
}
