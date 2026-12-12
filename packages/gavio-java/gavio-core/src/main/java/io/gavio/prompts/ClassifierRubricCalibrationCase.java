package io.gavio.prompts;

import io.gavio.types.Message;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/** One labeled prompt/answer pair used to calibrate a classifier rubric. */
public record ClassifierRubricCalibrationCase(
        String id,
        List<Message> messages,
        String response,
        String expectedLabel) {

    public ClassifierRubricCalibrationCase {
        if (id == null || id.isBlank()) {
            throw new IllegalArgumentException("rubric calibration case id must not be empty");
        }
        messages = List.copyOf(messages == null ? List.of() : messages);
        if (messages.isEmpty()) {
            throw new IllegalArgumentException("rubric calibration messages must be a non-empty array");
        }
        if (response == null) {
            throw new IllegalArgumentException("rubric calibration response must be a string");
        }
        if (!"pass".equals(expectedLabel) && !"fail".equals(expectedLabel)) {
            throw new IllegalArgumentException("rubric calibration expectedLabel must be pass or fail");
        }
    }

    @SuppressWarnings("unchecked")
    public static ClassifierRubricCalibrationCase fromMap(Map<String, Object> data) {
        if (!(data.get("id") instanceof String id)
                || !(data.get("response") instanceof String response)
                || !(data.get("expectedLabel") instanceof String expectedLabel)
                || !(data.get("messages") instanceof List<?> rawMessages)) {
            throw new IllegalArgumentException("rubric calibration case requires id, messages, response, and expectedLabel");
        }
        List<Message> messages = new ArrayList<>();
        for (Object raw : rawMessages) {
            if (!(raw instanceof Map<?, ?> message)) {
                throw new IllegalArgumentException("rubric calibration messages must contain objects");
            }
            if (!(message.get("role") instanceof String) || !(message.get("content") instanceof String)) {
                throw new IllegalArgumentException("rubric calibration messages require string role and content fields");
            }
            messages.add(Message.from(message));
        }
        return new ClassifierRubricCalibrationCase(
                id,
                messages,
                response,
                expectedLabel);
    }

    public Map<String, Object> toMap() {
        List<Object> messageMaps = new ArrayList<>();
        for (Message message : messages) {
            messageMaps.add(message.toMap());
        }
        return Map.of(
                "id", id,
                "messages", messageMaps,
                "response", response,
                "expectedLabel", expectedLabel);
    }
}
