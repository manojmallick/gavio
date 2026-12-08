package io.gavio.prompts;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.function.BiFunction;

/** Prompt eval suite. */
public record EvalSuite(String id, List<EvalCase> cases) {

    public EvalSuite {
        cases = List.copyOf(cases);
    }

    @SuppressWarnings("unchecked")
    public static EvalSuite fromMap(Map<String, Object> data) {
        List<EvalCase> cases = new ArrayList<>();
        for (Object raw : (List<Object>) data.getOrDefault("cases", List.of())) {
            cases.add(EvalCase.fromMap((Map<String, Object>) raw));
        }
        return new EvalSuite(String.valueOf(data.get("id")), cases);
    }

    public EvalReport run(
            PromptRegistry registry,
            BiFunction<RenderedPrompt, EvalCase, String> complete) {
        List<EvalCaseResult> results = new ArrayList<>();
        for (EvalCase c : cases) {
            RenderedPrompt prompt = registry.render(c.templateId(), c.variables(), c.templateVersion());
            String output = complete.apply(prompt, c);
            results.add(toResult(c, prompt, output, null, null));
        }
        return new EvalReport(id, results);
    }

    /** Run judge-enabled cases asynchronously. Cases without a judge stay on the deterministic path. */
    public CompletableFuture<EvalReport> runAsync(
            PromptRegistry registry,
            BiFunction<RenderedPrompt, EvalCase, String> complete,
            ClassifierJudge judge) {
        return runAsync(registry, complete, judge, null);
    }

    /** Run classifier and criteria judge cases asynchronously. */
    public CompletableFuture<EvalReport> runAsync(
            PromptRegistry registry,
            BiFunction<RenderedPrompt, EvalCase, String> complete,
            ClassifierJudge judge,
            CriteriaJudge criteriaJudge) {
        List<EvalCaseResult> results = new ArrayList<>();
        ClassifierJudge activeJudge = judge == null ? new ClassifierJudge(List.of()) : judge;
        CriteriaJudge activeCriteriaJudge = criteriaJudge == null ? new CriteriaJudge(List.of()) : criteriaJudge;
        CompletableFuture<Void> chain = CompletableFuture.completedFuture(null);
        for (EvalCase testCase : cases) {
            chain = chain.thenCompose(ignored -> {
                RenderedPrompt prompt = registry.render(
                        testCase.templateId(), testCase.variables(), testCase.templateVersion());
                String output = complete.apply(prompt, testCase);
                if (testCase.judge() == null && testCase.criteriaJudge() == null) {
                    results.add(toResult(testCase, prompt, output, null, null));
                    return CompletableFuture.completedFuture(null);
                }
                if (testCase.criteriaJudge() != null) {
                    CriteriaJudgeRequest request = new CriteriaJudgeRequest(
                            testCase.id(),
                            testCase.templateId(),
                            prompt.lineage().templateVersion(),
                            prompt.messages(),
                            testCase.criteriaJudge().criteria(),
                            output);
                    return activeCriteriaJudge.evaluate(request, testCase.criteriaJudge())
                            .thenAccept(result -> results.add(toResult(testCase, prompt, output, null, result)));
                }
                JudgeRequest request = new JudgeRequest(
                        testCase.id(),
                        testCase.templateId(),
                        prompt.lineage().templateVersion(),
                        prompt.messages(),
                        testCase.judge().criteria(),
                        output);
                return activeJudge.evaluate(request, testCase.judge())
                        .thenAccept(result -> results.add(toResult(testCase, prompt, output, result, null)));
            });
        }
        return chain.thenApply(ignored -> new EvalReport(id, results));
    }

    private static EvalCaseResult toResult(
            EvalCase testCase,
            RenderedPrompt prompt,
            String output,
            ClassifierJudgeResult judge,
            CriteriaJudgeResult criteriaJudge) {
        List<EvalAssertionResult> assertions = new ArrayList<>();
        for (EvalAssertion assertion : testCase.assertions()) {
            assertions.add(assertion.check(output));
        }
        int passedCount = 0;
        for (EvalAssertionResult assertion : assertions) {
            if (assertion.passed()) {
                passedCount++;
            }
        }
        int passedCriteria = 0;
        if (criteriaJudge != null) {
            for (CriteriaJudgeOutcome result : criteriaJudge.results()) {
                if (result.passed()) {
                    passedCriteria++;
                }
            }
        }
        boolean passed = passedCount == assertions.size()
                && (judge == null || judge.passed())
                && (criteriaJudge == null || criteriaJudge.passed());
        int checks = assertions.size() + (criteriaJudge == null ? 0 : criteriaJudge.results().size())
                + (judge == null ? 0 : 1);
        double score = checks == 0
                ? 0.0
                : EvalReport.round8((double) (passedCount + passedCriteria
                        + (judge != null && judge.passed() ? 1 : 0)) / checks);
        return new EvalCaseResult(
                testCase.id(),
                testCase.templateId(),
                prompt.lineage().templateVersion(),
                passed,
                score,
                sha256(output),
                assertions,
                prompt.lineage(),
                passed ? null : testCase.triage(),
                judge,
                criteriaJudge);
    }

    private static String sha256(String value) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256")
                    .digest(value.getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(digest);
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException("SHA-256 unavailable", e);
        }
    }
}
