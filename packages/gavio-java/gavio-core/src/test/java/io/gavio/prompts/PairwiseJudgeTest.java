package io.gavio.prompts;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import io.gavio.json.Json;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import org.junit.jupiter.api.Test;

class PairwiseJudgeTest {

    @Test
    @SuppressWarnings("unchecked")
    void sharedVectorsMapBothRandomizedOrdersAndTies() throws Exception {
        Map<String, Object> vectors = loadVectors();
        for (Map<String, Object> vector : (List<Map<String, Object>>) vectors.get("cases")) {
            String winner = PairwiseJudge.resolveWinner(
                    (String) vector.get("preference"), (String) vector.get("candidateOrder"));
            assertEquals(vector.get("expectedWinner"), winner);
            assertEquals(
                    vector.get("expectedPassed"), "candidate".equals(winner) || "tie".equals(winner));
        }
    }

    @Test
    void randomizesResponseOrderAndKeepsResultsMetadataOnly() {
        List<PairwiseJudgeRequest> observed = new ArrayList<>();
        PairwiseJudgeAdapter adapter = new PairwiseJudgeAdapter() {
            @Override
            public String name() {
                return "fixture";
            }

            @Override
            public CompletableFuture<PairwiseJudgeResponse> judge(PairwiseJudgeRequest request) {
                observed.add(request);
                return CompletableFuture.completedFuture(new PairwiseJudgeResponse("first"));
            }
        };
        PairwiseJudgeResult candidateFirst = new PairwiseJudge(List.of(adapter), () -> true)
                .evaluate(
                        "case",
                        "prompt",
                        List.of(),
                        new PairwiseJudgeConfig("Prefer helpfulness."),
                        "candidate secret",
                        "baseline secret",
                        "2.0.0",
                        "1.0.0")
                .join();
        assertEquals("candidate secret", observed.get(0).firstResponse());
        assertEquals("candidate", candidateFirst.winner());
        assertEquals("first", candidateFirst.candidateOrder());
        String report = Json.write(candidateFirst.toMap());
        assertFalse(report.contains("candidate secret"));
        assertFalse(report.contains("baseline secret"));

        PairwiseJudgeResult baselineFirst = new PairwiseJudge(List.of(adapter), () -> false)
                .evaluate(
                        "case",
                        "prompt",
                        List.of(),
                        new PairwiseJudgeConfig("Prefer helpfulness."),
                        "candidate",
                        "baseline",
                        "2.0.0",
                        "1.0.0")
                .join();
        assertEquals("baseline", observed.get(1).firstResponse());
        assertEquals("baseline", baselineFirst.winner());
        assertFalse(baselineFirst.passed());
    }

    @Test
    void fallsBackWhenUnavailableAndFailsClosedWithoutAnAdapter() {
        PairwiseJudgeAdapter offline = new PairwiseJudgeAdapter() {
            @Override
            public String name() {
                return "offline";
            }

            @Override
            public CompletableFuture<PairwiseJudgeResponse> judge(PairwiseJudgeRequest request) {
                return CompletableFuture.failedFuture(new JudgeUnavailableException("offline"));
            }
        };
        PairwiseJudgeAdapter fallback = new PairwiseJudgeAdapter() {
            @Override
            public String name() {
                return "fallback";
            }

            @Override
            public CompletableFuture<PairwiseJudgeResponse> judge(PairwiseJudgeRequest request) {
                return CompletableFuture.completedFuture(new PairwiseJudgeResponse("tie"));
            }
        };
        PairwiseJudgeConfig config = new PairwiseJudgeConfig("Compare answer quality.");
        PairwiseJudgeResult result = new PairwiseJudge(List.of(offline, fallback), () -> true)
                .evaluate("case", "prompt", List.of(), config, "candidate", "baseline", "2.0.0", "1.0.0")
                .join();
        assertTrue(result.passed());
        assertEquals("fallback", result.adapter());
        assertEquals(2, result.attempts());
        assertEquals(List.of("judge_unavailable"), result.flags());

        PairwiseJudgeResult unavailable = new PairwiseJudge(List.of(), () -> false)
                .evaluate("case", "prompt", List.of(), config, "candidate", "baseline", "2.0.0", "1.0.0")
                .join();
        assertEquals("unavailable", unavailable.availability());
        assertFalse(unavailable.passed());
        assertEquals(null, unavailable.winner());
    }

    @Test
    void comparesImmediatePreviousVersionAndFeedsThePromptGate() {
        PromptRegistry registry = new PromptRegistry(templates().stream().map(PromptTemplate::fromMap).toList());
        Map<String, Object> evalCase = pairwiseCase();
        EvalSuite suite = EvalSuite.fromMap(Map.of("id", "pairwise-suite", "cases", List.of(evalCase)));
        List<String> completedVersions = new ArrayList<>();
        PairwiseJudgeAdapter adapter = new PairwiseJudgeAdapter() {
            @Override
            public String name() {
                return "fixture";
            }

            @Override
            public CompletableFuture<PairwiseJudgeResponse> judge(PairwiseJudgeRequest request) {
                return CompletableFuture.completedFuture(new PairwiseJudgeResponse(
                        request.firstResponse().equals("candidate answer") ? "first" : "second"));
            }
        };
        EvalReport report = suite.runAsync(
                        registry,
                        (prompt, testCase) -> {
                            String version = prompt.lineage().templateVersion();
                            completedVersions.add(version);
                            return "2.0.0".equals(version) ? "candidate answer" : "baseline answer";
                        },
                        null,
                        null,
                        new PairwiseJudge(List.of(adapter), () -> true))
                .join();

        assertEquals(List.of("2.0.0", "1.0.0"), completedVersions);
        assertEquals("1.0.0", report.cases().get(0).pairwiseJudge().baselineVersion());
        assertEquals(1.0, report.score(), 1e-9);
        PromptVersionGate gate = PromptEvalWorkflow.evaluate(
                report,
                new PromptEvalLink("support-answer", "2.0.0", "pairwise-suite", null, null, 0.0, Map.of()));
        assertTrue(gate.passed());

        EvalSuite singleVersion = new EvalSuite("single", List.of(EvalCase.fromMap(evalCase)));
        PromptRegistry oneTemplate = new PromptRegistry(List.of(PromptTemplate.fromMap(templates().get(1))));
        RuntimeException error = assertThrows(RuntimeException.class, () -> singleVersion.runAsync(
                        oneTemplate,
                        (_prompt, _case) -> "candidate",
                        null,
                        null,
                        new PairwiseJudge(List.of(adapter), () -> true))
                .join());
        assertTrue(error.getCause().getMessage().contains("requires a previous registered prompt version"));
    }

    @Test
    void fileRunnerUsesCandidateBaselineOutputsAndIncludesWorkflowGate() throws Exception {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("id", "pairwise-suite");
        payload.put("templates", templates());
        payload.put("cases", List.of(pairwiseCase()));
        payload.put("outputs", Map.of("pairwise-case", Map.of(
                "candidate", "candidate answer", "baseline", "baseline answer")));
        payload.put("promptEvalLinks", List.of(Map.of(
                "promptId", "support-answer", "promptVersion", "2.0.0", "suiteId", "pairwise-suite")));
        Path suitePath = Files.createTempFile("gavio-pairwise-eval", ".json");
        Files.writeString(suitePath, Json.write(payload));
        PairwiseJudgeAdapter adapter = new PairwiseJudgeAdapter() {
            @Override
            public String name() {
                return "fixture";
            }

            @Override
            public CompletableFuture<PairwiseJudgeResponse> judge(PairwiseJudgeRequest request) {
                return CompletableFuture.completedFuture(new PairwiseJudgeResponse(
                        request.firstResponse().equals("candidate answer") ? "first" : "second"));
            }
        };
        EvalRunResult result = EvalRunner.run(
                suitePath,
                new EvalRunner.Options(
                        List.of(), null, null, 0.0, null, null, new PairwiseJudge(List.of(adapter), () -> true)));
        assertTrue(result.workflow().passed());
        assertEquals(1.0, result.report().score(), 1e-9);
        String serialized = Json.write(result.toMap());
        assertFalse(serialized.contains("candidate answer"));
        assertFalse(serialized.contains("baseline answer"));
    }

    private static Map<String, Object> pairwiseCase() {
        Map<String, Object> data = new LinkedHashMap<>();
        data.put("id", "pairwise-case");
        data.put("templateId", "support-answer");
        data.put("templateVersion", "2.0.0");
        data.put("variables", Map.of("question", "How do I reset my password?"));
        data.put("assertions", List.of());
        data.put("judge", Map.of("type", "pairwise", "criteria", "Prefer a correct and helpful answer."));
        return data;
    }

    private static List<Map<String, Object>> templates() {
        List<Map<String, Object>> templates = new ArrayList<>();
        templates.add(template("1.0.0"));
        templates.add(template("2.0.0"));
        return templates;
    }

    private static Map<String, Object> template(String version) {
        return Map.of(
                "id", "support-answer",
                "version", version,
                "messages", List.of(Map.of("role", "user", "content", "{{question}}")));
    }

    private static Map<String, Object> loadVectors() throws Exception {
        return Json.parseObject(Files.readString(repoRoot().resolve("test-vectors/prompts/pairwise-judge.json")));
    }

    private static Path repoRoot() {
        Path cwd = Path.of("").toAbsolutePath();
        for (Path path = cwd; path != null; path = path.getParent()) {
            if (Files.isDirectory(path.resolve("test-vectors"))) return path;
        }
        throw new AssertionError("repository root not found from " + cwd);
    }
}
