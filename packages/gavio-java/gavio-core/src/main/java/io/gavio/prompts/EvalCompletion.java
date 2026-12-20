package io.gavio.prompts;

import java.util.Map;

/** Generated text plus an optional Tool Runtime replay record. */
public record EvalCompletion(String output, Map<String, Object> toolRuntimeRecord) {

    public EvalCompletion(String output) {
        this(output, null);
    }
}
