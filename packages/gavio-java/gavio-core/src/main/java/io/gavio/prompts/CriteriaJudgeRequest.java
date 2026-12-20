package io.gavio.prompts;

import io.gavio.types.Message;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Transient criteria-judge input. It contains prompt/response text and must not enter reports. */
public record CriteriaJudgeRequest(
        String caseId,
        String templateId,
        String templateVersion,
        List<Message> messages,
        List<CriteriaJudgeCriterion> criteria,
        String response,
        Map<String, Object> taskRecord) {

    public static final String SCHEMA_VERSION = "gavio.criteria-judge-request.v1";

    public CriteriaJudgeRequest {
        messages = List.copyOf(messages);
        criteria = List.copyOf(criteria);
        taskRecord = taskRecord == null ? null : Map.copyOf(taskRecord);
    }

    public CriteriaJudgeRequest(
            String caseId,
            String templateId,
            String templateVersion,
            List<Message> messages,
            List<CriteriaJudgeCriterion> criteria,
            String response) {
        this(caseId, templateId, templateVersion, messages, criteria, response, null);
    }

    public Map<String, Object> toMap() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("schemaVersion", SCHEMA_VERSION);
        out.put("caseId", caseId);
        out.put("templateId", templateId);
        out.put("templateVersion", templateVersion);
        List<Object> messageMaps = new ArrayList<>();
        for (Message message : messages) {
            messageMaps.add(message.toMap());
        }
        out.put("messages", messageMaps);
        List<Object> criterionMaps = new ArrayList<>();
        for (CriteriaJudgeCriterion criterion : criteria) {
            criterionMaps.add(criterion.toMap());
        }
        out.put("criteria", criterionMaps);
        out.put("response", response);
        if (taskRecord != null) {
            out.put("taskRecord", taskRecord);
        }
        return out;
    }
}
