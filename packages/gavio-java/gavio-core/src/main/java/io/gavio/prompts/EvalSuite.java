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
            BiFunction<RenderedPrompt, EvalCase, ?> complete) {
        if (cases.stream().anyMatch(c -> c.judge() != null
                || c.criteriaJudge() != null
                || c.pairwiseJudge() != null
                || c.taskJudge() != null)) {
            return runAsync(registry, complete, null, null, null).join();
        }
        List<EvalCaseResult> results = new ArrayList<>();
        for (EvalCase c : cases) {
            RenderedPrompt prompt = registry.render(c.templateId(), c.variables(), c.templateVersion());
            EvalCompletion completion = normalizeCompletion(complete.apply(prompt, c));
            results.add(toResult(
                    c, prompt, completion.output(), completion.toolRuntimeRecord(), null, null, null, null));
        }
        return new EvalReport(id, results);
    }

    /** Run judge-enabled cases asynchronously. Cases without a judge stay on the deterministic path. */
    public CompletableFuture<EvalReport> runAsync(
            PromptRegistry registry,
            BiFunction<RenderedPrompt, EvalCase, ?> complete,
            ClassifierJudge judge) {
        return runAsync(registry, complete, judge, null);
    }

    /** Run classifier and criteria judge cases asynchronously. */
    public CompletableFuture<EvalReport> runAsync(
            PromptRegistry registry,
            BiFunction<RenderedPrompt, EvalCase, ?> complete,
            ClassifierJudge judge,
            CriteriaJudge criteriaJudge) {
        return runAsync(registry, complete, judge, criteriaJudge, null);
    }

    /** Run classifier, criteria, and pairwise judge cases asynchronously. */
    public CompletableFuture<EvalReport> runAsync(
            PromptRegistry registry,
            BiFunction<RenderedPrompt, EvalCase, ?> complete,
            ClassifierJudge judge,
            CriteriaJudge criteriaJudge,
            PairwiseJudge pairwiseJudge) {
        List<PreparedCase> prepared = new ArrayList<>();
        List<JudgeRequest> requests = new ArrayList<>();
        List<ClassifierJudgeConfig> configs = new ArrayList<>();
        List<CompletableFuture<CriteriaJudgeResult>> criteriaFutures = new ArrayList<>();
        List<CompletableFuture<PairwiseJudgeResult>> pairwiseFutures = new ArrayList<>();
        ClassifierJudge activeJudge = judge == null ? new ClassifierJudge(List.of()) : judge;
        CriteriaJudge activeCriteriaJudge = criteriaJudge == null ? new CriteriaJudge(List.of()) : criteriaJudge;
        PairwiseJudge activePairwiseJudge = pairwiseJudge == null ? new PairwiseJudge(List.of()) : pairwiseJudge;
        for (EvalCase testCase : cases) {
            RenderedPrompt prompt = registry.render(
                    testCase.templateId(), testCase.variables(), testCase.templateVersion());
            EvalCompletion completion = normalizeCompletion(complete.apply(prompt, testCase));
            String output = completion.output();
            Integer judgeIndex = null;
            Integer criteriaJudgeIndex = null;
            Integer pairwiseJudgeIndex = null;
            Integer taskJudgeIndex = null;
            String taskRecordRootRunId = null;
            TaskJudgeResult taskJudgeFailure = null;
            if (testCase.judge() != null) {
                judgeIndex = requests.size();
                requests.add(new JudgeRequest(
                        testCase.id(),
                        testCase.templateId(),
                        prompt.lineage().templateVersion(),
                        prompt.messages(),
                        testCase.judge().criteria(),
                        output));
                configs.add(testCase.judge());
            }
            if (testCase.criteriaJudge() != null) {
                CriteriaJudgeRequest request = new CriteriaJudgeRequest(
                        testCase.id(),
                        testCase.templateId(),
                        prompt.lineage().templateVersion(),
                        prompt.messages(),
                        testCase.criteriaJudge().criteria(),
                        output);
                criteriaJudgeIndex = criteriaFutures.size();
                criteriaFutures.add(activeCriteriaJudge.evaluate(request, testCase.criteriaJudge()));
            }
            if (testCase.taskJudge() != null) {
                taskRecordRootRunId = taskRecordRootRunId(completion.taskRecord());
                if (taskRecordRootRunId == null) {
                    String reason = completion.taskRecord() == null
                            ? "task_record_missing"
                            : "task_record_invalid";
                    taskJudgeFailure = TaskJudgeResult.failed(reason);
                } else {
                    CriteriaJudgeRequest request = new CriteriaJudgeRequest(
                            testCase.id(),
                            testCase.templateId(),
                            prompt.lineage().templateVersion(),
                            prompt.messages(),
                            testCase.taskJudge().criteria(),
                            output,
                            completion.taskRecord());
                    taskJudgeIndex = criteriaFutures.size();
                    criteriaFutures.add(activeCriteriaJudge.evaluate(request, testCase.taskJudge()));
                }
            }
            if (testCase.pairwiseJudge() != null) {
                String candidateVersion = prompt.lineage().templateVersion();
                List<String> versions = registry.versions(testCase.templateId());
                int versionIndex = versions.indexOf(candidateVersion);
                if (versionIndex < 0) {
                    return CompletableFuture.failedFuture(new IllegalArgumentException(
                            "pairwise judge could not resolve candidate version "
                                    + testCase.templateId() + "@" + candidateVersion));
                }
                if (versionIndex == 0) {
                    return CompletableFuture.failedFuture(new IllegalArgumentException(
                            "pairwise judge requires a previous registered prompt version for "
                                    + testCase.templateId() + "@" + candidateVersion));
                }
                String baselineVersion = versions.get(versionIndex - 1);
                RenderedPrompt baselinePrompt = registry.render(
                        testCase.templateId(), testCase.variables(), baselineVersion);
                String baselineOutput = normalizeCompletion(complete.apply(baselinePrompt, testCase)).output();
                pairwiseJudgeIndex = pairwiseFutures.size();
                pairwiseFutures.add(activePairwiseJudge.evaluate(
                        testCase.id(),
                        testCase.templateId(),
                        prompt.messages(),
                        testCase.pairwiseJudge(),
                        output,
                        baselineOutput,
                        candidateVersion,
                        baselineVersion));
            }
            prepared.add(new PreparedCase(
                    testCase,
                    prompt,
                    output,
                    completion.toolRuntimeRecord(),
                    judgeIndex,
                    criteriaJudgeIndex,
                    pairwiseJudgeIndex,
                    taskJudgeIndex,
                    taskRecordRootRunId,
                    taskJudgeFailure));
        }
        List<CompletableFuture<?>> auxiliaryFutures = new ArrayList<>();
        auxiliaryFutures.addAll(criteriaFutures);
        auxiliaryFutures.addAll(pairwiseFutures);
        CompletableFuture<Void> auxiliaryDone = CompletableFuture.allOf(
                auxiliaryFutures.toArray(CompletableFuture[]::new));
        return activeJudge.evaluateBatch(requests, configs).thenCombine(auxiliaryDone, (judgeResults, ignored) -> {
            List<EvalCaseResult> results = new ArrayList<>();
            for (PreparedCase item : prepared) {
                ClassifierJudgeResult judgeResult = item.judgeIndex() == null
                        ? null
                        : judgeResults.get(item.judgeIndex());
                CriteriaJudgeResult criteriaResult = item.criteriaJudgeIndex() == null
                        ? null
                        : criteriaFutures.get(item.criteriaJudgeIndex()).join();
                PairwiseJudgeResult pairwiseResult = item.pairwiseJudgeIndex() == null
                        ? null
                        : pairwiseFutures.get(item.pairwiseJudgeIndex()).join();
                TaskJudgeResult taskJudgeResult = item.taskJudgeFailure();
                if (item.taskJudgeIndex() != null) {
                    taskJudgeResult = TaskJudgeResult.judged(
                            item.taskRecordRootRunId(),
                            criteriaFutures.get(item.taskJudgeIndex()).join());
                }
                results.add(toResult(
                        item.testCase(),
                        item.prompt(),
                        item.output(),
                        item.toolRuntimeRecord(),
                        judgeResult,
                        criteriaResult,
                        pairwiseResult,
                        taskJudgeResult));
            }
            return new EvalReport(id, results);
        });
    }

    private record PreparedCase(
            EvalCase testCase,
            RenderedPrompt prompt,
            String output,
            Map<String, Object> toolRuntimeRecord,
            Integer judgeIndex,
            Integer criteriaJudgeIndex,
            Integer pairwiseJudgeIndex,
            Integer taskJudgeIndex,
            String taskRecordRootRunId,
            TaskJudgeResult taskJudgeFailure) {}

    private static EvalCaseResult toResult(
            EvalCase testCase,
            RenderedPrompt prompt,
            String output,
            Map<String, Object> toolRuntimeRecord,
            ClassifierJudgeResult judge,
            CriteriaJudgeResult criteriaJudge,
            PairwiseJudgeResult pairwiseJudge,
            TaskJudgeResult taskJudge) {
        List<EvalAssertionResult> assertions = new ArrayList<>();
        for (EvalAssertion assertion : testCase.assertions()) {
            assertions.add(assertion.check(output, toolRuntimeRecord));
        }
        int passedCount = 0;
        for (EvalAssertionResult assertion : assertions) {
            if (assertion.passed()) {
                passedCount++;
            }
        }
        int passedCriteria = criteriaJudge == null ? 0 : (int) criteriaJudge.results().stream()
                .filter(CriteriaJudgeOutcome::passed).count();
        CriteriaJudgeResult taskCriteria = taskJudge == null ? null : taskJudge.criteriaJudge();
        int passedTaskCriteria = taskCriteria == null ? 0 : (int) taskCriteria.results().stream()
                .filter(CriteriaJudgeOutcome::passed).count();
        boolean passed = passedCount == assertions.size()
                && (judge == null || judge.passed())
                && (criteriaJudge == null || criteriaJudge.passed())
                && (pairwiseJudge == null || pairwiseJudge.passed())
                && (taskJudge == null || taskJudge.passed());
        int checks = assertions.size() + (criteriaJudge == null ? 0 : criteriaJudge.results().size())
                + (taskCriteria == null ? (taskJudge == null ? 0 : 1) : taskCriteria.results().size())
                + (judge == null ? 0 : 1) + (pairwiseJudge == null ? 0 : 1);
        double score = checks == 0
                ? 0.0
                : EvalReport.round8((double) (passedCount + passedCriteria
                        + passedTaskCriteria
                        + (judge != null && judge.passed() ? 1 : 0)
                        + (pairwiseJudge != null && pairwiseJudge.passed() ? 1 : 0)) / checks);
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
                criteriaJudge,
                pairwiseJudge,
                taskJudge);
    }

    private static String taskRecordRootRunId(Map<String, Object> taskRecord) {
        if (taskRecord == null) return null;
        Object raw = taskRecord.containsKey("rootRunId")
                ? taskRecord.get("rootRunId")
                : taskRecord.get("root_run_id");
        if (!(raw instanceof String rootRunId) || rootRunId.trim().isEmpty()) return null;
        return rootRunId.trim();
    }

    private static EvalCompletion normalizeCompletion(Object completion) {
        if (completion instanceof EvalCompletion result) return result;
        if (completion instanceof String output) return new EvalCompletion(output);
        throw new IllegalArgumentException("eval completion must return a string or EvalCompletion");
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
