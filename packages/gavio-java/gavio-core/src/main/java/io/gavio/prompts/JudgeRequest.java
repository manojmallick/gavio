package io.gavio.prompts;

import io.gavio.types.Message;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Transient judge input. It contains prompt/response text and must not be written to reports or logs. */
public record JudgeRequest(
        String caseId,
        String templateId,
        String templateVersion,
        List<Message> messages,
        String criteria,
        String response) {

    public static final String SCHEMA_VERSION = "gavio.classifier-judge-request.v1";

    public JudgeRequest {
        messages = List.copyOf(messages);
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
        out.put("criteria", criteria);
        out.put("response", response);
        out.put("labels", List.of("pass", "fail"));
        return out;
    }
}
