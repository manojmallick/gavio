package io.gavio.prompts;

import java.util.Map;

/** Final generated text plus optional replay and root task records. */
public record EvalCompletion(
        String output,
        Map<String, Object> toolRuntimeRecord,
        Map<String, Object> taskRecord) {

    public EvalCompletion(String output) {
        this(output, null, null);
    }

    public EvalCompletion(String output, Map<String, Object> toolRuntimeRecord) {
        this(output, toolRuntimeRecord, null);
    }
}
