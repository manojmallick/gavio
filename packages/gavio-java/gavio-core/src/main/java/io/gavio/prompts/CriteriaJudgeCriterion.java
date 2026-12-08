package io.gavio.prompts;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.regex.Pattern;

/** One named rubric point. Its text is sent to the adapter but omitted from reports. */
public record CriteriaJudgeCriterion(String id, String text) {

    private static final Pattern ID = Pattern.compile("[A-Za-z0-9][A-Za-z0-9._:-]{0,127}");

    public CriteriaJudgeCriterion {
        if (id == null || !ID.matcher(id).matches()) {
            throw new IllegalArgumentException("criterion id must be 1-128 identifier characters");
        }
        if (text == null || text.isBlank()) {
            throw new IllegalArgumentException("criterion text must not be empty");
        }
    }

    public static CriteriaJudgeCriterion fromMap(Map<String, Object> data) {
        if (!(data.get("id") instanceof String id) || !(data.get("text") instanceof String text)) {
            throw new IllegalArgumentException("criteria require string id and text fields");
        }
        return new CriteriaJudgeCriterion(
                id,
                text);
    }

    public Map<String, Object> toMap() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("id", id);
        out.put("text", text);
        return out;
    }
}
