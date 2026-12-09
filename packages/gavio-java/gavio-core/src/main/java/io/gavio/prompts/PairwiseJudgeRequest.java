package io.gavio.prompts;

import io.gavio.types.Message;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Transient randomized judge input; it contains response content and must not be logged. */
public record PairwiseJudgeRequest(
        String caseId,
        String templateId,
        List<Message> messages,
        String criteria,
        String firstResponse,
        String secondResponse) {

    public static final String SCHEMA_VERSION = "gavio.pairwise-judge-request.v1";

    public PairwiseJudgeRequest {
        messages = List.copyOf(messages == null ? List.of() : messages);
    }

    public Map<String, Object> toMap() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("schemaVersion", SCHEMA_VERSION);
        out.put("caseId", caseId);
        out.put("templateId", templateId);
        List<Object> messageMaps = new ArrayList<>();
        for (Message message : messages) {
            messageMaps.add(message.toMap());
        }
        out.put("messages", messageMaps);
        out.put("criteria", criteria);
        out.put("firstResponse", firstResponse);
        out.put("secondResponse", secondResponse);
        return out;
    }
}
