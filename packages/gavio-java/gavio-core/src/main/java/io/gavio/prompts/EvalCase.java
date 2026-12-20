package io.gavio.prompts;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/** One prompt eval case. */
public record EvalCase(
        String id,
        String templateId,
        String templateVersion,
        Map<String, Object> variables,
        List<EvalAssertion> assertions,
        Map<String, Object> metadata,
        EvalFailureTriage triage,
        ClassifierJudgeConfig judge,
        CriteriaJudgeConfig criteriaJudge,
        PairwiseJudgeConfig pairwiseJudge,
        CriteriaJudgeConfig taskJudge) {

    public EvalCase {
        variables = Map.copyOf(variables == null ? Map.of() : variables);
        assertions = List.copyOf(assertions == null ? List.of() : assertions);
        metadata = Map.copyOf(metadata == null ? Map.of() : EvalFailureTriage.sanitize(metadata));
        int judgePolicies = (judge == null ? 0 : 1)
                + (criteriaJudge == null ? 0 : 1)
                + (pairwiseJudge == null ? 0 : 1);
        if (judgePolicies > 1) {
            throw new IllegalArgumentException("an eval case may use only one judge policy");
        }
    }

    public EvalCase(
            String id,
            String templateId,
            String templateVersion,
            Map<String, Object> variables,
            List<EvalAssertion> assertions,
            Map<String, Object> metadata,
            EvalFailureTriage triage,
            ClassifierJudgeConfig judge,
            CriteriaJudgeConfig criteriaJudge,
            PairwiseJudgeConfig pairwiseJudge) {
        this(id, templateId, templateVersion, variables, assertions, metadata, triage,
                judge, criteriaJudge, pairwiseJudge, null);
    }

    public EvalCase(
            String id,
            String templateId,
            String templateVersion,
            Map<String, Object> variables,
            List<EvalAssertion> assertions,
            Map<String, Object> metadata,
            EvalFailureTriage triage,
            ClassifierJudgeConfig judge,
            CriteriaJudgeConfig criteriaJudge) {
        this(id, templateId, templateVersion, variables, assertions, metadata, triage,
                judge, criteriaJudge, null, null);
    }

    public EvalCase(
            String id,
            String templateId,
            String templateVersion,
            Map<String, Object> variables,
            List<EvalAssertion> assertions,
            Map<String, Object> metadata,
            EvalFailureTriage triage,
            ClassifierJudgeConfig judge) {
        this(id, templateId, templateVersion, variables, assertions, metadata, triage,
                judge, null, null, null);
    }

    public EvalCase(
            String id,
            String templateId,
            String templateVersion,
            Map<String, Object> variables,
            List<EvalAssertion> assertions,
            Map<String, Object> metadata) {
        this(id, templateId, templateVersion, variables, assertions, metadata,
                null, null, null, null, null);
    }

    public EvalCase(
            String id,
            String templateId,
            String templateVersion,
            Map<String, Object> variables,
            List<EvalAssertion> assertions,
            Map<String, Object> metadata,
            EvalFailureTriage triage) {
        this(id, templateId, templateVersion, variables, assertions, metadata,
                triage, null, null, null, null);
    }

    @SuppressWarnings("unchecked")
    public static EvalCase fromMap(Map<String, Object> data) {
        List<EvalAssertion> assertions = new ArrayList<>();
        for (Object raw : (List<Object>) data.getOrDefault("assertions", List.of())) {
            assertions.add(EvalAssertion.fromMap((Map<String, Object>) raw));
        }
        Map<String, Object> metadata = (Map<String, Object>) data.getOrDefault("metadata", Map.of());
        Object rawTriage = data.get("triage");
        if (rawTriage == null && metadata.get("triage") instanceof Map<?, ?> t) {
            rawTriage = t;
        }
        Object rawJudge = data.get("judge");
        Object rawTaskJudge = data.get("taskJudge");
        ClassifierJudgeConfig classifierJudge = null;
        CriteriaJudgeConfig criteriaJudge = null;
        PairwiseJudgeConfig pairwiseJudge = null;
        if (rawJudge instanceof Map<?, ?> judgeMap) {
            Map<String, Object> parsedJudge = (Map<String, Object>) judgeMap;
            if ("criteria".equals(parsedJudge.get("type"))) {
                criteriaJudge = CriteriaJudgeConfig.fromMap(parsedJudge);
            } else if ("pairwise".equals(parsedJudge.get("type"))) {
                pairwiseJudge = PairwiseJudgeConfig.fromMap(parsedJudge);
            } else {
                classifierJudge = ClassifierJudgeConfig.fromMap(parsedJudge);
            }
        }
        CriteriaJudgeConfig taskJudge = rawTaskJudge instanceof Map<?, ?> taskJudgeMap
                ? CriteriaJudgeConfig.fromMap((Map<String, Object>) taskJudgeMap)
                : null;
        return new EvalCase(
                String.valueOf(data.get("id")),
                String.valueOf(data.get("templateId")),
                (String) data.get("templateVersion"),
                (Map<String, Object>) data.getOrDefault("variables", Map.of()),
                assertions,
                metadata,
                rawTriage instanceof Map<?, ?> t
                        ? EvalFailureTriage.fromMap((Map<String, Object>) t)
                        : null,
                classifierJudge,
                criteriaJudge,
                pairwiseJudge,
                taskJudge);
    }
}
