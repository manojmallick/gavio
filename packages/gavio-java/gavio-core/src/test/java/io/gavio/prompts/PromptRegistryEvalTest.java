package io.gavio.prompts;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import io.gavio.json.Json;
import io.gavio.types.Message;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;

class PromptRegistryEvalTest {

    @Test
    @SuppressWarnings("unchecked")
    void promptRegistryRendersSharedVectorsWithoutRawLineageContent() throws Exception {
        Map<String, Object> vectors = loadVector();
        Map<String, Object> templateVector = ((List<Map<String, Object>>) vectors.get("templates")).get(0);
        PromptRegistry registry = new PromptRegistry();
        registry.register(PromptTemplate.fromMap(templateVector));

        RenderedPrompt rendered =
                registry.render((String) templateVector.get("id"), (Map<String, Object>) templateVector.get("variables"));

        assertEquals(messages(templateVector.get("expectedMessages")), rendered.messages());
        Map<String, Object> expectedLineage = (Map<String, Object>) templateVector.get("expectedLineage");
        assertEquals(expectedLineage.get("templateId"), rendered.lineage().templateId());
        assertEquals(expectedLineage.get("templateVersion"), rendered.lineage().templateVersion());
        assertEquals(expectedLineage.get("variables"), rendered.lineage().variables());
        assertFalse(rendered.lineage().toMap().containsKey("renderedPrompt"));
    }

    @Test
    @SuppressWarnings("unchecked")
    void promptRegistryReportsMissingRequiredVariables() throws Exception {
        Map<String, Object> templateVector = ((List<Map<String, Object>>) loadVector().get("templates")).get(0);
        PromptRegistry registry = new PromptRegistry();
        registry.register(PromptTemplate.fromMap(templateVector));
        Map<String, Object> variables = new java.util.LinkedHashMap<>((Map<String, Object>) templateVector.get("variables"));
        variables.remove("topic");

        IllegalArgumentException error = assertThrows(
                IllegalArgumentException.class,
                () -> registry.render((String) templateVector.get("id"), variables));

        assertTrue(error.getMessage().contains("topic"));
    }

    @Test
    @SuppressWarnings("unchecked")
    void evalSuiteRunsSharedVectorsWithoutRawOutputs() throws Exception {
        Map<String, Object> vectors = loadVector();
        PromptRegistry registry = new PromptRegistry();
        for (Map<String, Object> rawTemplate : (List<Map<String, Object>>) vectors.get("templates")) {
            registry.register(PromptTemplate.fromMap(rawTemplate));
        }
        Map<String, Object> suiteVector = (Map<String, Object>) vectors.get("suite");
        EvalSuite suite = EvalSuite.fromMap(suiteVector);
        Map<String, String> outputs = new java.util.HashMap<>();
        for (Map<String, Object> c : (List<Map<String, Object>>) suiteVector.get("cases")) {
            outputs.put((String) c.get("id"), (String) c.get("mockOutput"));
        }

        EvalReport report = suite.run(registry, (_prompt, c) -> outputs.get(c.id()));
        Map<String, Object> data = report.toMap();
        Map<String, Object> expected = (Map<String, Object>) suiteVector.get("expectedReport");

        assertEquals(expected.get("suiteId"), data.get("suiteId"));
        assertEquals(((Number) expected.get("totalCases")).intValue(), data.get("totalCases"));
        assertEquals(((Number) expected.get("passedCases")).intValue(), data.get("passedCases"));
        assertEquals(((Number) expected.get("failedCases")).intValue(), data.get("failedCases"));
        assertEquals(((Number) expected.get("score")).doubleValue(), ((Number) data.get("score")).doubleValue(), 1e-9);

        List<Map<String, Object>> cases = (List<Map<String, Object>>) data.get("cases");
        List<Map<String, Object>> expectedCases = (List<Map<String, Object>>) suiteVector.get("cases");
        for (int i = 0; i < cases.size(); i++) {
            Map<String, Object> expectedCase = (Map<String, Object>) expectedCases.get(i).get("expected");
            assertEquals(expectedCase.get("passed"), cases.get(i).get("passed"));
            assertEquals(((Number) expectedCase.get("score")).doubleValue(),
                    ((Number) cases.get(i).get("score")).doubleValue(), 1e-9);
            assertEquals(64, String.valueOf(cases.get(i).get("outputHash")).length());
        }
        String serialized = Json.write(data);
        for (String contentKey : (List<String>) vectors.get("contentKeys")) {
            assertFalse(serialized.contains("\"" + contentKey + "\""));
        }
        for (Map<String, Object> c : expectedCases) {
            assertFalse(serialized.contains((String) c.get("mockOutput")));
        }
    }

    @Test
    @SuppressWarnings("unchecked")
    void trajectoryAssertionsGateSharedReplayVectorsAndKeepRecordsPrivate() throws Exception {
        Path vectorPath = repoRoot().resolve("test-vectors/prompts/trajectory-assertions.json");
        Map<String, Object> vectors = Json.parseObject(Files.readString(vectorPath));
        Map<String, Object> suite = (Map<String, Object>) vectors.get("suite");
        Map<String, Object> expectedReport = (Map<String, Object>) suite.get("expectedReport");

        EvalRunResult result = EvalRunner.run(vectorPath);
        Map<String, Object> report = result.report().toMap();
        assertFalse(result.passed());
        assertEquals(expectedReport.get("suiteId"), report.get("suiteId"));
        assertEquals(((Number) expectedReport.get("totalCases")).intValue(), report.get("totalCases"));
        assertEquals(((Number) expectedReport.get("passedCases")).intValue(), report.get("passedCases"));
        assertEquals(((Number) expectedReport.get("failedCases")).intValue(), report.get("failedCases"));
        assertEquals(
                ((Number) expectedReport.get("score")).doubleValue(),
                ((Number) report.get("score")).doubleValue(),
                1e-9);

        List<Map<String, Object>> results = (List<Map<String, Object>>) report.get("cases");
        List<Map<String, Object>> cases = (List<Map<String, Object>>) suite.get("cases");
        for (int i = 0; i < results.size(); i++) {
            Map<String, Object> expected = (Map<String, Object>) cases.get(i).get("expected");
            assertEquals(expected.get("passed"), results.get(i).get("passed"));
            assertEquals(
                    ((Number) expected.get("score")).doubleValue(),
                    ((Number) results.get(i).get("score")).doubleValue(),
                    1e-9);
        }

        String serialized = Json.write(result.toMap());
        for (String contentKey : (List<String>) vectors.get("contentKeys")) {
            assertFalse(serialized.contains("\"" + contentKey + "\""));
        }
        for (Map<String, Object> testCase : cases) {
            Map<String, Object> completion = (Map<String, Object>) testCase.get("mockCompletion");
            assertFalse(serialized.contains((String) completion.get("output")));
        }
    }

    @Test
    @SuppressWarnings("unchecked")
    void classifierJudgeRunsSharedThresholdAndFallbackVectorsWithoutPersistingInput() throws Exception {
        Map<String, Object> vectors = loadClassifierJudgeVector();
        Map<String, Object> rawRequest = (Map<String, Object>) vectors.get("request");
        for (Map<String, Object> vector : (List<Map<String, Object>>) vectors.get("cases")) {
            List<JudgeAdapter> adapters = new ArrayList<>();
            for (Map<String, Object> step : (List<Map<String, Object>>) vector.get("adapterResults")) {
                adapters.add(vectorAdapter(step));
            }
            JudgeRequest request = new JudgeRequest(
                    (String) vector.get("id"),
                    (String) rawRequest.get("templateId"),
                    (String) rawRequest.get("templateVersion"),
                    messages(rawRequest.get("messages")),
                    (String) rawRequest.get("criteria"),
                    (String) rawRequest.get("response"));
            assertEquals(JudgeRequest.SCHEMA_VERSION, request.toMap().get("schemaVersion"));
            Map<String, Object> config = (Map<String, Object>) vector.get("config");
            assertEquals(Json.write(config), Json.write(ClassifierJudgeConfig.fromMap(config).toMap()));
            Map<String, Object> responseVector = ((List<Map<String, Object>>) vector.get("adapterResults")).stream()
                    .filter(step -> step.containsKey("response"))
                    .map(step -> (Map<String, Object>) step.get("response"))
                    .findFirst()
                    .orElse(null);
            if (responseVector != null) {
                assertEquals(
                        Json.write(responseVector),
                        Json.write(ClassifierJudgeResponse.fromMap(responseVector).toMap()));
            }

            ClassifierJudgeResult result = new ClassifierJudge(adapters)
                    .evaluate(request, ClassifierJudgeConfig.fromMap(config))
                    .join();

            Map<String, Object> expected = (Map<String, Object>) vector.get("expected");
            assertEquals(Json.write(expected), Json.write(result.toMap()));
            String serialized = Json.write(result.toMap());
            assertFalse(serialized.contains((String) rawRequest.get("criteria")));
            assertFalse(serialized.contains((String) rawRequest.get("response")));
            assertFalse(serialized.contains((String) ((Map<String, Object>) ((List<Object>) rawRequest.get("messages")).get(0)).get("content")));
        }
    }

    @Test
    @SuppressWarnings("unchecked")
    void criteriaJudgeRunsSharedCoverageFallbackAndPrivacyVectors() throws Exception {
        Map<String, Object> vectors = loadCriteriaJudgeVector();
        Map<String, Object> rawRequest = (Map<String, Object>) vectors.get("request");
        Map<String, Object> configMap = Map.of("type", "criteria", "criteria", rawRequest.get("criteria"));
        CriteriaJudgeConfig config = CriteriaJudgeConfig.fromMap(configMap);
        CriteriaJudgeRequest request = new CriteriaJudgeRequest(
                (String) rawRequest.get("caseId"),
                (String) rawRequest.get("templateId"),
                (String) rawRequest.get("templateVersion"),
                messages(rawRequest.get("messages")),
                config.criteria(),
                (String) rawRequest.get("response"));
        assertEquals(CriteriaJudgeRequest.SCHEMA_VERSION, request.toMap().get("schemaVersion"));

        for (Map<String, Object> vector : (List<Map<String, Object>>) vectors.get("cases")) {
            List<CriteriaJudgeAdapter> adapters = new ArrayList<>();
            for (Map<String, Object> step : (List<Map<String, Object>>) vector.get("adapterResults")) {
                adapters.add(criteriaVectorAdapter(step));
            }
            CriteriaJudge judge = new CriteriaJudge(adapters);
            if (vector.containsKey("expectedError")) {
                RuntimeException error = assertThrows(RuntimeException.class, () -> judge.evaluate(request, config).join());
                assertTrue(error.getCause().getMessage().contains((String) vector.get("expectedError")));
                continue;
            }

            Map<String, Object> result = judge.evaluate(request, config).join().toMap();
            assertEquals(Json.write(vector.get("expected")), Json.write(result));
            String serialized = Json.write(result);
            assertFalse(serialized.contains((String) rawRequest.get("response")));
            assertFalse(serialized.contains((String) ((Map<String, Object>) ((List<Object>) rawRequest.get("messages")).get(0)).get("content")));
            for (Map<String, Object> criterion : (List<Map<String, Object>>) rawRequest.get("criteria")) {
                assertFalse(serialized.contains((String) criterion.get("text")));
            }
        }
    }

    @Test
    @SuppressWarnings("unchecked")
    void criteriaJudgeScoresEachCriterionInEvalSuiteAndFileRunner() throws Exception {
        Map<String, Object> vectors = loadVector();
        List<Map<String, Object>> templateVectors = (List<Map<String, Object>>) vectors.get("templates");
        PromptRegistry registry = new PromptRegistry();
        for (Map<String, Object> template : templateVectors) {
            registry.register(PromptTemplate.fromMap(template));
        }
        Map<String, Object> rawRequest = (Map<String, Object>) loadCriteriaJudgeVector().get("request");
        Map<String, Object> configMap = Map.of("type", "criteria", "criteria", rawRequest.get("criteria"));
        Map<String, Object> caseMap = new java.util.LinkedHashMap<>();
        caseMap.put("id", "criteria-case");
        caseMap.put("templateId", templateVectors.get(0).get("id"));
        caseMap.put("templateVersion", templateVectors.get(0).get("version"));
        caseMap.put("variables", templateVectors.get(0).get("variables"));
        caseMap.put("assertions", List.of());
        caseMap.put("judge", configMap);
        CriteriaJudgeAdapter mixed = new CriteriaJudgeAdapter() {
            @Override
            public String name() {
                return "mixed";
            }

            @Override
            public CompletableFuture<CriteriaJudgeResponse> judge(CriteriaJudgeRequest request) {
                return CompletableFuture.completedFuture(new CriteriaJudgeResponse(List.of(
                        new CriteriaJudgeVerdict("refund-policy", "pass", "Explains the outcome."),
                        new CriteriaJudgeVerdict("next-step", "fail", "No next step is offered."))));
            }
        };
        String output = (String) rawRequest.get("response");
        CriteriaJudge criteriaJudge = new CriteriaJudge(List.of(mixed));
        EvalSuite suite = EvalSuite.fromMap(Map.of("id", "criteria", "cases", List.of(caseMap)));
        EvalReport report = suite.runAsync(registry, (_prompt, _case) -> output, null, criteriaJudge).join();
        assertFalse(report.cases().get(0).passed());
        assertEquals(0.5, report.cases().get(0).score(), 1e-9);
        String serialized = Json.write(report.toMap());
        assertFalse(serialized.contains(output));
        for (Map<String, Object> criterion : (List<Map<String, Object>>) rawRequest.get("criteria")) {
            assertFalse(serialized.contains((String) criterion.get("text")));
        }

        Map<String, Object> fileCase = new java.util.LinkedHashMap<>(caseMap);
        fileCase.put("mockOutput", output);
        Path suitePath = Files.createTempFile("gavio-criteria-eval", ".json");
        Files.writeString(suitePath, Json.write(Map.of(
                "id", "criteria-file",
                "templates", List.of(templateVectors.get(0)),
                "cases", List.of(fileCase))));
        EvalRunResult fileResult = EvalRunner.run(
                suitePath,
                new EvalRunner.Options(List.of(), null, null, 0.0, null, criteriaJudge));
        assertFalse(fileResult.report().cases().get(0).passed());
        assertEquals(0.5, fileResult.report().cases().get(0).score(), 1e-9);
        assertFalse(Json.write(fileResult.toMap()).contains(output));
    }

    @Test
    @SuppressWarnings("unchecked")
    void taskJudgeVectorsLinkRecordsAndReportSuccessByVersion() throws Exception {
        Map<String, Object> vector = loadTaskJudgeVector();
        Map<String, Object> judgeResponses = (Map<String, Object>) vector.get("judgeResponses");
        List<String> rootRunIds = new ArrayList<>();
        CriteriaJudgeAdapter adapter = new CriteriaJudgeAdapter() {
            @Override
            public String name() {
                return "task-fixture";
            }

            @Override
            @SuppressWarnings("unchecked")
            public CompletableFuture<CriteriaJudgeResponse> judge(CriteriaJudgeRequest request) {
                assertTrue(request.taskRecord() != null);
                rootRunIds.add((String) request.taskRecord().get("rootRunId"));
                Map<String, Object> response = (Map<String, Object>) judgeResponses.get(request.caseId());
                List<CriteriaJudgeVerdict> results = new ArrayList<>();
                for (Map<String, Object> item : (List<Map<String, Object>>) response.get("results")) {
                    results.add(new CriteriaJudgeVerdict(
                            (String) item.get("criterionId"),
                            (String) item.get("verdict"),
                            (String) item.get("reason")));
                }
                return CompletableFuture.completedFuture(new CriteriaJudgeResponse(results));
            }
        };
        Path vectorPath = repoRoot().resolve("test-vectors/prompts/task-judge.json");
        EvalRunResult result = EvalRunner.run(
                vectorPath,
                new EvalRunner.Options(List.of(), null, null, 0.0, null, new CriteriaJudge(List.of(adapter))));
        EvalReport report = result.report();
        Map<String, Object> wire = result.toMap();
        List<EvalCaseResult> cases = report.cases();

        assertEquals(4, report.totalCases());
        assertEquals(1, report.passedCases());
        assertEquals(4, report.taskJudgeCount());
        assertEquals(1, report.taskSuccessCount());
        assertEquals(0.25, report.taskSuccessRate(), 1e-9);
        assertEquals(List.of("root-run-pass", "root-run-fail"), rootRunIds);
        assertTrue(cases.get(0).taskJudge().passed());
        assertEquals("root-run-pass", cases.get(0).taskJudge().taskRecordRootRunId());
        assertFalse(cases.get(1).taskJudge().passed());
        assertEquals("task_record_missing", cases.get(2).taskJudge().reason());
        assertEquals("task_record_invalid", cases.get(3).taskJudge().reason());

        Map<String, Object> workflow = (Map<String, Object>) wire.get("workflow");
        List<Map<String, Object>> gates = (List<Map<String, Object>>) workflow.get("gates");
        assertEquals(2, gates.get(0).get("taskJudgeCount"));
        assertEquals(1, gates.get(0).get("taskSuccessCount"));
        assertEquals(0.5, (Double) gates.get(0).get("taskSuccessRate"), 1e-9);
        assertEquals(2, gates.get(1).get("taskJudgeCount"));
        assertEquals(0, gates.get(1).get("taskSuccessCount"));
        assertEquals(0.0, (Double) gates.get(1).get("taskSuccessRate"), 1e-9);

        String serialized = Json.write(wire);
        for (String privateValue : List.of(
                "PRIVATE TASK OUTPUT",
                "trace-private-pass",
                "agent-private-pass",
                "session-private-pass",
                "private_tool_pass",
                "private_tool_fail")) {
            assertFalse(serialized.contains(privateValue));
        }
        assertTrue(serialized.contains("[redacted]"));
    }

    @Test
    @SuppressWarnings("unchecked")
    void evalSuiteOnlyInvokesClassifierForOptedInCases() throws Exception {
        Map<String, Object> vectors = loadVector();
        List<Map<String, Object>> templateVectors = (List<Map<String, Object>>) vectors.get("templates");
        PromptRegistry registry = new PromptRegistry();
        for (Map<String, Object> template : templateVectors) {
            registry.register(PromptTemplate.fromMap(template));
        }
        Map<String, Object> suiteVector = (Map<String, Object>) vectors.get("suite");
        EvalSuite deterministic = EvalSuite.fromMap(suiteVector);
        AtomicInteger calls = new AtomicInteger();
        JudgeAdapter counting = new JudgeAdapter() {
            @Override
            public String name() {
                return "counting";
            }

            @Override
            public CompletableFuture<ClassifierJudgeResponse> judge(JudgeRequest request) {
                calls.incrementAndGet();
                return CompletableFuture.completedFuture(new ClassifierJudgeResponse("pass", 1.0));
            }
        };
        Map<String, String> outputs = new java.util.HashMap<>();
        for (Map<String, Object> c : (List<Map<String, Object>>) suiteVector.get("cases")) {
            outputs.put((String) c.get("id"), (String) c.get("mockOutput"));
        }
        deterministic.runAsync(registry, (_prompt, testCase) -> outputs.get(testCase.id()), new ClassifierJudge(List.of(counting))).join();
        assertEquals(0, calls.get());

        Map<String, Object> classifierVectors = loadClassifierJudgeVector();
        Map<String, Object> rawRequest = (Map<String, Object>) classifierVectors.get("request");
        Map<String, Object> caseMap = new java.util.LinkedHashMap<>();
        caseMap.put("id", "semantic-refund");
        caseMap.put("templateId", templateVectors.get(0).get("id"));
        caseMap.put("templateVersion", templateVectors.get(0).get("version"));
        caseMap.put("variables", templateVectors.get(0).get("variables"));
        caseMap.put("assertions", List.of());
        caseMap.put("judge", Map.of(
                "type", "classifier",
                "criteria", rawRequest.get("criteria"),
                "confidenceThreshold", 0.8,
                "onLowConfidence", "fail",
                "onUnavailable", "fail",
                "onEscalationExhausted", "fail"));
        EvalSuite semantic = EvalSuite.fromMap(Map.of("id", "semantic", "cases", List.of(caseMap)));
        ClassifierJudge judge = new ClassifierJudge(List.of(counting));
        EvalReport report = semantic.runAsync(registry, (_prompt, _case) -> (String) rawRequest.get("response"), judge).join();
        String serialized = Json.write(report.toMap());
        assertEquals(1, calls.get());
        assertTrue(report.cases().get(0).passed());
        assertEquals(1.0, report.cases().get(0).score(), 1e-9);
        assertTrue(report.cases().get(0).judge() != null);
        assertFalse(serialized.contains((String) rawRequest.get("criteria")));
        assertFalse(serialized.contains((String) rawRequest.get("response")));
        assertFalse(serialized.contains((String) ((Map<String, Object>) ((List<Object>) rawRequest.get("messages")).get(0)).get("content")));
    }

    @Test
    @SuppressWarnings("unchecked")
    void promptRegistryV2LoadsSignedFileAndResolvesSemverRanges() throws Exception {
        Map<String, Object> vector = loadV2Vector();
        Map<String, Object> manifest = (Map<String, Object>) vector.get("manifest");
        Map<String, Object> expected = (Map<String, Object>) vector.get("expected");
        String secret = (String) vector.get("signatureSecret");
        Path manifestPath = Files.createTempFile("gavio-prompts", ".json");
        Files.writeString(manifestPath, Json.write(manifest));

        assertTrue(PromptManifests.verifySignature(manifest, secret));

        PromptRegistry registry = PromptRegistry.fromFile(manifestPath, secret);

        assertEquals(expected.get("latestVersion"), registry.get("support.reply").version());
        assertEquals(expected.get("caretVersion"), registry.get("support.reply", "^1.0.0").version());
        assertEquals(expected.get("tildeVersion"), registry.get("support.reply", "~1.1.0").version());
        assertEquals(expected.get("rangeVersion"), registry.get("support.reply", ">=1.0.0 <2.0.0").version());
        assertEquals("pending", registry.get("support.reply").approval().status());

        RenderedPrompt rendered = registry.render("support.reply", Map.of(
                "customerName", "Avery",
                "topic", "refund status",
                "orderId", "A-100"));
        assertEquals(expected.get("renderedMessage"), rendered.messages().get(rendered.messages().size() - 1).content());

        Map<String, Object> signedRoundTrip = registry.toSignedManifest(
                (String) vector.get("registryId"),
                (Map<String, Object>) vector.get("metadata"),
                secret,
                (String) ((Map<String, Object>) manifest.get("signature")).get("keyId"));
        assertEquals(
                ((Map<String, Object>) manifest.get("signature")).get("value"),
                ((Map<String, Object>) signedRoundTrip.get("signature")).get("value"));
    }

    @Test
    @SuppressWarnings("unchecked")
    void promptRegistryV2DiffIsMetadataSafe() throws Exception {
        Map<String, Object> vector = loadV2Vector();
        Map<String, Object> manifest = (Map<String, Object>) vector.get("manifest");
        Map<String, Object> expected = (Map<String, Object>) vector.get("expected");
        List<Map<String, Object>> rawTemplates = (List<Map<String, Object>>) manifest.get("templates");

        PromptDiff diff = PromptDiff.between(
                PromptTemplate.fromMap(rawTemplates.get(0)),
                PromptTemplate.fromMap(rawTemplates.get(1)));
        List<Map<String, Object>> changes = (List<Map<String, Object>>) diff.toMap().get("changes");

        assertEquals(expected.get("diffPaths"), changes.stream().map(change -> change.get("path")).toList());
        assertTrue(changes.stream()
                .filter(change -> String.valueOf(change.get("path")).startsWith("messages["))
                .allMatch(change -> change.containsKey("beforeHash") || change.containsKey("afterHash")));
        String serialized = Json.write(diff.toMap());
        for (String content : (List<String>) expected.get("contentKeys")) {
            assertFalse(serialized.contains(content));
        }
    }

    @Test
    @SuppressWarnings("unchecked")
    void promptRegistryV2RejectsBadSemverAndSignsDeterministically() throws Exception {
        Map<String, Object> vector = loadV2Vector();
        Map<String, Object> manifest = (Map<String, Object>) vector.get("manifest");
        Map<String, Object> badManifest = new java.util.LinkedHashMap<>(manifest);
        Map<String, Object> badTemplate =
                new java.util.LinkedHashMap<>(((List<Map<String, Object>>) manifest.get("templates")).get(0));
        badTemplate.put("version", "2026-07-12");
        badManifest.put("templates", List.of(badTemplate));

        assertThrows(
                IllegalArgumentException.class,
                () -> PromptRegistry.fromManifest(badManifest, null, true));

        Map<String, Object> unsigned = new java.util.LinkedHashMap<>(manifest);
        unsigned.remove("signature");
        Map<String, Object> signed = PromptManifests.sign(
                unsigned,
                (String) vector.get("signatureSecret"),
                (String) ((Map<String, Object>) manifest.get("signature")).get("keyId"));

        assertEquals(manifest.get("signature"), signed.get("signature"));
    }

    @Test
    @SuppressWarnings("unchecked")
    void promptEvalWorkflowGatesAndTriageMetadataAreSafe() throws Exception {
        Map<String, Object> vector = loadWorkflowVector();
        Map<String, Object> manifest = (Map<String, Object>) vector.get("manifest");
        Map<String, Object> suiteVector = (Map<String, Object>) vector.get("suite");
        Map<String, Object> expected = (Map<String, Object>) vector.get("expected");
        PromptRegistry registry = PromptRegistry.fromManifest(manifest);
        EvalSuite suite = EvalSuite.fromMap(suiteVector);
        Map<String, String> outputs = new java.util.HashMap<>();
        for (Map<String, Object> c : (List<Map<String, Object>>) suiteVector.get("cases")) {
            outputs.put((String) c.get("id"), (String) c.get("mockOutput"));
        }

        EvalReport report = suite.run(registry, (_prompt, c) -> outputs.get(c.id()));
        List<PromptEvalLink> links = PromptEvalWorkflow.linksFromManifest(manifest);
        PromptWorkflowResult workflow = PromptEvalWorkflow.evaluate(report, links);
        PromptVersionGate gate = workflow.gates().get(0);

        assertFalse(workflow.passed());
        assertEquals(expected.get("promptId"), gate.promptId());
        assertEquals(expected.get("promptVersion"), gate.promptVersion());
        assertEquals(((Number) expected.get("score")).doubleValue(), gate.score(), 1e-9);
        assertEquals(((Number) expected.get("baselineScore")).doubleValue(), gate.baselineScore(), 1e-9);
        assertEquals(((Number) expected.get("scoreDelta")).doubleValue(), gate.scoreDelta(), 1e-9);
        assertEquals(expected.get("failedCases"), gate.failedCases());

        EvalCaseResult failed = report.cases().stream()
                .filter(c -> c.id().equals("refund-leak"))
                .findFirst()
                .orElseThrow();
        Map<String, Object> expectedTriage = (Map<String, Object>) expected.get("triage");
        assertEquals(expectedTriage.get("category"), failed.triage().category());
        assertEquals(expectedTriage.get("severity"), failed.triage().severity());
        assertTrue(failed.triage().metadata().containsKey("outputHash"));
        assertFalse(failed.triage().metadata().containsKey("output"));
        assertTrue(report.cases().stream()
                .filter(c -> c.id().equals("refund-safe"))
                .findFirst()
                .orElseThrow()
                .triage() == null);

        String serialized = Json.write(Map.of("report", report.toMap(), "workflow", workflow.toMap()));
        assertWorkflowContentSafe(serialized, vector);
    }

    @Test
    @SuppressWarnings("unchecked")
    void promptReleaseBundleContainsPromptDiffAndEvalEvidence() throws Exception {
        Map<String, Object> vector = loadWorkflowVector();
        Map<String, Object> manifest = (Map<String, Object>) vector.get("manifest");
        Map<String, Object> suiteVector = (Map<String, Object>) vector.get("suite");
        Map<String, Object> expected = (Map<String, Object>) vector.get("expected");
        PromptRegistry registry = PromptRegistry.fromManifest(manifest);
        EvalSuite suite = EvalSuite.fromMap(suiteVector);
        Map<String, String> outputs = new java.util.HashMap<>();
        for (Map<String, Object> c : (List<Map<String, Object>>) suiteVector.get("cases")) {
            outputs.put((String) c.get("id"), (String) c.get("mockOutput"));
        }
        EvalReport report = suite.run(registry, (_prompt, c) -> outputs.get(c.id()));

        PromptReleaseBundle bundle = PromptEvalWorkflow.buildReleaseBundle(
                manifest,
                (String) expected.get("promptId"),
                (String) expected.get("promptVersion"),
                List.of(report),
                null,
                (String) expected.get("fromVersion"),
                "2026-07-12T12:00:00Z",
                null,
                Map.of());
        Map<String, Object> data = bundle.toMap();

        assertEquals("gavio.prompt-release-bundle.v1", data.get("schemaVersion"));
        assertEquals(
                Map.of("id", expected.get("promptId"), "version", expected.get("promptVersion")),
                data.get("prompt"));
        assertEquals(64, String.valueOf(((Map<String, Object>) data.get("manifest")).get("digest")).length());
        assertFalse((Boolean) data.get("passed"));
        assertEquals(
                expected.get("failedCases"),
                ((Map<String, Object>) ((List<Object>) data.get("gates")).get(0)).get("failedCases"));
        assertTrue((Boolean) ((Map<String, Object>) data.get("promptDiff")).get("hasChanges"));
        String serialized = Json.write(data);
        assertWorkflowContentSafe(serialized, vector);
    }

    @SuppressWarnings("unchecked")
    private static void assertWorkflowContentSafe(String serialized, Map<String, Object> vector) {
        for (String content : (List<String>) vector.get("contentKeys")) {
            if (content.equals("output") || content.equals("renderedPrompt")) {
                assertFalse(serialized.contains("\"" + content + "\""));
            } else {
                assertFalse(serialized.contains(content));
            }
        }
    }

    @SuppressWarnings("unchecked")
    private static List<Message> messages(Object raw) {
        List<Message> messages = new ArrayList<>();
        for (Map<String, Object> message : (List<Map<String, Object>>) raw) {
            messages.add(Message.of((String) message.get("role"), (String) message.get("content")));
        }
        return messages;
    }

    private static Map<String, Object> loadVector() throws Exception {
        return Json.parseObject(Files.readString(repoRoot().resolve("test-vectors/prompts/registry-evals.json")));
    }

    private static Map<String, Object> loadV2Vector() throws Exception {
        return Json.parseObject(Files.readString(repoRoot().resolve("test-vectors/prompts/registry-v2.json")));
    }

    private static Map<String, Object> loadWorkflowVector() throws Exception {
        return Json.parseObject(Files.readString(repoRoot().resolve("test-vectors/prompts/workflow.json")));
    }

    private static Map<String, Object> loadClassifierJudgeVector() throws Exception {
        return Json.parseObject(Files.readString(repoRoot().resolve("test-vectors/prompts/classifier-judge.json")));
    }

    private static Map<String, Object> loadCriteriaJudgeVector() throws Exception {
        return Json.parseObject(Files.readString(repoRoot().resolve("test-vectors/prompts/criteria-judge.json")));
    }

    private static Map<String, Object> loadTaskJudgeVector() throws Exception {
        return Json.parseObject(Files.readString(repoRoot().resolve("test-vectors/prompts/task-judge.json")));
    }

    @SuppressWarnings("unchecked")
    private static JudgeAdapter vectorAdapter(Map<String, Object> step) {
        return new JudgeAdapter() {
            @Override
            public String name() {
                return (String) step.get("name");
            }

            @Override
            public CompletableFuture<ClassifierJudgeResponse> judge(JudgeRequest request) {
                if (Boolean.TRUE.equals(step.get("unavailable"))) {
                    return CompletableFuture.failedFuture(new JudgeUnavailableException("fixture unavailable"));
                }
                return CompletableFuture.completedFuture(
                        ClassifierJudgeResponse.fromMap((Map<String, Object>) step.get("response")));
            }
        };
    }

    @SuppressWarnings("unchecked")
    private static CriteriaJudgeAdapter criteriaVectorAdapter(Map<String, Object> step) {
        return new CriteriaJudgeAdapter() {
            @Override
            public String name() {
                return (String) step.get("name");
            }

            @Override
            public CompletableFuture<CriteriaJudgeResponse> judge(CriteriaJudgeRequest request) {
                if (Boolean.TRUE.equals(step.get("unavailable"))) {
                    return CompletableFuture.failedFuture(new JudgeUnavailableException("fixture unavailable"));
                }
                return CompletableFuture.completedFuture(
                        CriteriaJudgeResponse.fromMap((Map<String, Object>) step.get("response")));
            }
        };
    }

    private static Path repoRoot() {
        Path cwd = Path.of("").toAbsolutePath();
        for (Path p = cwd; p != null; p = p.getParent()) {
            if (Files.isDirectory(p.resolve("test-vectors"))) {
                return p;
            }
        }
        throw new AssertionError("repository root not found from " + cwd);
    }
}
