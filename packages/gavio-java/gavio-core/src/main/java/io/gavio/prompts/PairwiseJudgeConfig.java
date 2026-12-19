package io.gavio.prompts;

import java.util.Map;

/** Per-case pairwise judging criteria. */
public record PairwiseJudgeConfig(String criteria) {

    public PairwiseJudgeConfig {
        if (criteria == null || criteria.isBlank()) {
            throw new IllegalArgumentException("pairwise judge criteria must not be empty");
        }
    }

    public static PairwiseJudgeConfig fromMap(Map<String, Object> data) {
        if (!"pairwise".equals(data.get("type"))) {
            throw new IllegalArgumentException("pairwise judge type must be pairwise");
        }
        Object criteria = data.get("criteria");
        if (!(criteria instanceof String value)) {
            throw new IllegalArgumentException("pairwise judge criteria must be a string");
        }
        return new PairwiseJudgeConfig(value);
    }
}
