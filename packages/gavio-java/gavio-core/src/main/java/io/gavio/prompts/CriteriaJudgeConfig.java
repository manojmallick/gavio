package io.gavio.prompts;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/** Per-case rubric policy for criteria-based judging. */
public record CriteriaJudgeConfig(List<CriteriaJudgeCriterion> criteria) {

    public CriteriaJudgeConfig {
        criteria = List.copyOf(criteria == null ? List.of() : criteria);
        if (criteria.isEmpty()) {
            throw new IllegalArgumentException("criteria judge requires at least one criterion");
        }
        Set<String> ids = new HashSet<>();
        for (CriteriaJudgeCriterion criterion : criteria) {
            if (!ids.add(criterion.id())) {
                throw new IllegalArgumentException("criteria judge criterion ids must be unique");
            }
        }
    }

    @SuppressWarnings("unchecked")
    public static CriteriaJudgeConfig fromMap(Map<String, Object> data) {
        if (!"criteria".equals(data.get("type"))) {
            throw new IllegalArgumentException("criteria judge type must be criteria");
        }
        Object raw = data.get("criteria");
        if (!(raw instanceof List<?> list)) {
            throw new IllegalArgumentException("criteria judge criteria must be a list");
        }
        List<CriteriaJudgeCriterion> criteria = new ArrayList<>();
        for (Object item : list) {
            if (!(item instanceof Map<?, ?> map)) {
                throw new IllegalArgumentException("criteria judge criteria must contain objects");
            }
            criteria.add(CriteriaJudgeCriterion.fromMap((Map<String, Object>) map));
        }
        return new CriteriaJudgeConfig(criteria);
    }
}
