package io.gavio.interceptors.pii;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import io.gavio.GavioException.McpGovernanceBlockedException;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.interceptors.InterceptorContext;
import io.gavio.interceptors.audit.AuditInterceptor;
import io.gavio.interceptors.audit.AuditRecord;
import io.gavio.interceptors.audit.AuditSink;
import io.gavio.json.Json;
import io.gavio.types.Message;
import io.gavio.types.Provider;
import io.gavio.types.ToolCall;
import io.gavio.types.ToolChoice;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.stream.Stream;
import org.junit.jupiter.api.DynamicTest;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestFactory;

class McpGovernanceTest {

    private static final String IBAN = "NL91ABNA0417164300";
    private static final String SECRET = "sk-ant-abcdef0123456789ABCDEF0123";

    private static Path vectorFile() {
        Path dir = Path.of("").toAbsolutePath();
        while (dir != null) {
            Path candidate = dir.resolve("test-vectors/mcp-governance/cases.json");
            if (Files.isRegularFile(candidate)) {
                return candidate;
            }
            dir = dir.getParent();
        }
        throw new IllegalStateException("could not locate MCP governance vectors");
    }

    private static Path replicaVectorFile() {
        Path dir = Path.of("").toAbsolutePath();
        while (dir != null) {
            Path candidate = dir.resolve("test-vectors/mcp-governance/replicas.json");
            if (Files.isRegularFile(candidate)) {
                return candidate;
            }
            dir = dir.getParent();
        }
        throw new IllegalStateException("could not locate MCP replica governance vectors");
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> cases() throws IOException {
        Object parsed = Json.parseObject(Files.readString(vectorFile())).get("cases");
        return (List<Map<String, Object>>) parsed;
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> replicaVectors() throws IOException {
        return Json.parseObject(Files.readString(replicaVectorFile()));
    }

    @TestFactory
    @SuppressWarnings("unchecked")
    Stream<DynamicTest> sharedVectors() throws IOException {
        return cases().stream().map(testCase -> DynamicTest.dynamicTest(
                String.valueOf(testCase.get("id")), () -> {
                    Map<String, Object> expected = (Map<String, Object>) testCase.get("expected");
                    McpGovernanceInterceptor.McpCallEvaluation result =
                            McpGovernanceInterceptor.evaluateMcpCall(
                                    (String) testCase.get("server"),
                                    String.valueOf(testCase.get("tool")),
                                    (Map<String, Object>) testCase.get("arguments"),
                                    Set.copyOf((List<String>) testCase.get("allowedServers")));
                    assertEquals(expected.getOrDefault("server", testCase.get("server")), result.server());
                    assertEquals(expected.getOrDefault("tool", testCase.get("tool")), result.tool());
                    assertEquals(expected.get("allowed"), result.allowed());
                    assertEquals(expected.get("arguments"), result.arguments());
                    assertEquals(expected.get("redactedEntityTypes"), result.redactedEntityTypes());
                }));
    }

    private static Map<String, Object> mcpTool(String server, String name) {
        Map<String, Object> definition = new LinkedHashMap<>();
        definition.put("name", name);
        definition.put("parameters", Map.of("type", "object", "properties", Map.of()));
        Map<String, Object> metadata = new LinkedHashMap<>();
        metadata.put("server", server);
        definition.put("mcp", metadata);
        return definition;
    }

    private static GavioRequest request(List<Map<String, Object>> tools, List<Message> messages) {
        return GavioRequest.builder()
                .traceId("t-mcp")
                .model("mock")
                .provider(Provider.MOCK)
                .messages(messages)
                .tools(tools)
                .build();
    }

    @Test
    void filtersUnlistedServersAndRedactsCallsAndResults() {
        McpGovernanceInterceptor guard = new McpGovernanceInterceptor(Set.of("payments"));
        InterceptorContext ctx = new InterceptorContext("t-mcp");
        GavioRequest request = request(List.of(
                mcpTool("payments", "transfer"),
                mcpTool("unknown", "lookup"),
                Map.of("name", "local_search", "parameters", Map.of("type", "object"))),
                List.of(Message.of("user", "make the transfer")));

        GavioRequest filtered = guard.before(request, ctx).join();
        assertEquals(List.of("transfer", "local_search"),
                filtered.tools().stream().map(tool -> String.valueOf(tool.get("name"))).toList());

        GavioResponse response = GavioResponse.builder()
                .traceId("t-mcp").content("").model("mock").provider("mock")
                .toolCalls(List.of(new ToolCall("call-1", "transfer", Map.of(
                        "iban", IBAN,
                        "credential", SECRET))))
                .build();
        GavioResponse governed = guard.after(response, ctx).join();
        assertEquals(Map.of(
                "iban", "[MCP_REDACTED:IBAN]",
                "credential", "[MCP_REDACTED:SECRET]"), governed.toolCalls().get(0).arguments());

        InterceptorContext resultCtx = new InterceptorContext("t-mcp-result");
        GavioRequest resultRequest = request(List.of(mcpTool("payments", "transfer")), List.of(
                Message.toolResult("call-1", "Processed " + IBAN + " with credential " + SECRET,
                        "transfer", false)));
        GavioRequest cleanRequest = guard.before(resultRequest, resultCtx).join();
        assertFalse(cleanRequest.messages().get(0).content().contains(IBAN));
        assertFalse(cleanRequest.messages().get(0).content().contains(SECRET));
        assertTrue(cleanRequest.messages().get(0).content().contains("[MCP_REDACTED:IBAN]"));
        assertTrue(cleanRequest.messages().get(0).content().contains("[MCP_REDACTED:SECRET]"));
        assertEquals("redact", ((Map<?, ?>) ((List<?>) resultCtx.state()
                .get("mcp_governance_events")).get(0)).get("action"));
        assertEquals(List.of("IBAN", "SECRET"), ((Map<?, ?>) ((List<?>) resultCtx.state()
                .get("mcp_governance_events")).get(0)).get("redactedEntityTypes"));
    }

    @Test
    void blocksUnlistedCallsAndAuditsMetadataOnly() {
        List<AuditRecord> records = new ArrayList<>();
        AuditSink sink = record -> {
            records.add(record);
            return CompletableFuture.completedFuture(null);
        };
        AuditInterceptor audit = new AuditInterceptor(sink);
        McpGovernanceInterceptor guard = new McpGovernanceInterceptor(Set.of("payments"));
        GavioRequest request = request(List.of(mcpTool("unknown", "transfer")),
                List.of(Message.of("user", "make the transfer")));
        InterceptorContext ctx = new InterceptorContext("t-mcp-blocked");
        audit.before(request, ctx).join();
        guard.before(request, ctx).join();

        GavioResponse response = GavioResponse.builder()
                .traceId("t-mcp-blocked").content("").model("mock").provider("mock")
                .toolCalls(List.of(new ToolCall("call-2", "transfer", Map.of("iban", IBAN))))
                .build();
        assertThrows(CompletionException.class, () -> guard.after(response, ctx).join());
        audit.onError(new McpGovernanceBlockedException("unknown", "transfer", "server_not_allowlisted"), ctx);

        AuditRecord record = records.get(0);
        assertEquals("blocked", record.status());
        assertEquals("deny", record.mcpCalls().get(0).get("action"));
        assertFalse(record.toJson().contains(IBAN));
        assertFalse(record.toJson().contains("\"arguments\""));
    }

    @Test
    void auditsExplicitlySelectedUnlistedToolAsDenied() {
        List<AuditRecord> records = new ArrayList<>();
        AuditSink sink = record -> {
            records.add(record);
            return CompletableFuture.completedFuture(null);
        };
        AuditInterceptor audit = new AuditInterceptor(sink);
        McpGovernanceInterceptor guard = new McpGovernanceInterceptor(Set.of("payments"));
        GavioRequest request = GavioRequest.builder()
                .traceId("t-mcp-choice")
                .model("mock")
                .provider(Provider.MOCK)
                .message("user", "make the transfer")
                .tools(List.of(mcpTool("unknown", "transfer")))
                .toolChoice(ToolChoice.tool("transfer"))
                .build();
        InterceptorContext ctx = new InterceptorContext("t-mcp-choice");
        audit.before(request, ctx).join();
        assertThrows(CompletionException.class, () -> guard.before(request, ctx).join());
        audit.onError(new McpGovernanceBlockedException(
                "unknown", "transfer", "server_not_allowlisted"), ctx);

        AuditRecord record = records.get(0);
        assertEquals("blocked", record.status());
        assertEquals(List.of(Map.of(
                "server", "unknown",
                "tool", "transfer",
                "direction", "call",
                "action", "deny",
                "redactedEntityTypes", List.of())), record.mcpCalls());
    }

    @Test
    void auditsAllowListedCallsWithoutRawArguments() {
        List<AuditRecord> records = new ArrayList<>();
        AuditSink sink = record -> {
            records.add(record);
            return CompletableFuture.completedFuture(null);
        };
        AuditInterceptor audit = new AuditInterceptor(sink);
        McpGovernanceInterceptor guard = new McpGovernanceInterceptor(Set.of("payments"));
        GavioRequest request = request(List.of(mcpTool("payments", "transfer")),
                List.of(Message.toolResult("call-result-5",
                        "Processed " + IBAN + " with credential " + SECRET, "transfer", false)));
        InterceptorContext ctx = new InterceptorContext("t-mcp-allowed");
        audit.before(request, ctx).join();
        guard.before(request, ctx).join();
        GavioResponse response = GavioResponse.builder()
                .traceId("t-mcp-allowed").content("").model("mock").provider("mock")
                .toolCalls(List.of(new ToolCall("call-5", "transfer", Map.of("iban", IBAN))))
                .build();

        GavioResponse governed = guard.after(response, ctx).join();
        audit.after(governed, ctx).join();
        AuditRecord record = records.get(0);
        assertEquals(List.of(
                Map.of("server", "payments", "tool", "transfer", "direction", "result",
                        "action", "redact", "redactedEntityTypes", List.of("IBAN", "SECRET")),
                Map.of("server", "payments", "tool", "transfer", "direction", "call",
                        "action", "redact", "redactedEntityTypes", List.of("IBAN"))),
                record.mcpCalls());
        assertFalse(record.toJson().contains(IBAN));
        assertFalse(record.toJson().contains(SECRET));
        assertFalse(record.toJson().contains("Processed"));
        assertFalse(record.toJson().contains("\"arguments\""));
    }

    @Test
    void failsClosedWhenMcpDefinitionsReuseAToolNameAcrossServers() {
        McpGovernanceInterceptor guard = new McpGovernanceInterceptor(Set.of("payments", "crm"));
        InterceptorContext ctx = new InterceptorContext("t-mcp-ambiguous");
        GavioRequest request = request(List.of(
                mcpTool("payments", "lookup"), mcpTool("crm", "lookup")),
                List.of(Message.of("user", "look this up")));
        guard.before(request, ctx).join();
        GavioResponse response = GavioResponse.builder()
                .traceId("t-mcp-ambiguous").content("").model("mock").provider("mock")
                .toolCalls(List.of(new ToolCall("call-3", "lookup", Map.of("query", "safe"))))
                .build();

        CompletionException error = assertThrows(CompletionException.class,
                () -> guard.after(response, ctx).join());
        assertTrue(error.getCause() instanceof McpGovernanceBlockedException);
        assertTrue(error.getCause().getMessage().contains("ambiguous_tool"));
    }

    @Test
    void keepsMcpRedactionsIntactWhenPiiGuardRestoresRequestValues() {
        PiiGuard pii = new PiiGuard();
        McpGovernanceInterceptor mcp = new McpGovernanceInterceptor(Set.of("payments"));
        GavioRequest request = request(List.of(mcpTool("payments", "transfer")), List.of(
                Message.of("user", "Please transfer " + IBAN)));
        InterceptorContext ctx = new InterceptorContext("t-mcp-restore");
        GavioRequest piiRequest = pii.before(request, ctx).join();
        mcp.before(piiRequest, ctx).join();
        GavioResponse response = GavioResponse.builder()
                .traceId("t-mcp-restore").content("").model("mock").provider("mock")
                .toolCalls(List.of(new ToolCall("call-4", "transfer", Map.of("iban", IBAN))))
                .build();

        GavioResponse governed = mcp.after(response, ctx).join();
        GavioResponse restored = pii.after(governed, ctx).join();
        assertEquals("[MCP_REDACTED:IBAN]", restored.toolCalls().get(0).arguments().get("iban"));
        assertFalse(restored.toolCalls().get(0).arguments().toString().contains(IBAN));
    }

    @Test
    @SuppressWarnings("unchecked")
    void keepsDecisionsAndAuditMetadataRequestScopedAcrossIndependentReplicas() throws IOException {
        List<AuditRecord> records = new CopyOnWriteArrayList<>();
        AuditSink sink = record -> {
            records.add(record);
            return CompletableFuture.completedFuture(null);
        };
        Map<String, Object> vectors = replicaVectors();
        Set<String> allowedServers = Set.copyOf((List<String>) vectors.get("allowedServers"));
        Map<String, Replica> replicas = Map.of(
                "replica-a", new Replica(
                        new McpGovernanceInterceptor(allowedServers), new AuditInterceptor(sink, false)),
                "replica-b", new Replica(
                        new McpGovernanceInterceptor(allowedServers), new AuditInterceptor(sink, false)));
        List<Map<String, Object>> scenarios = (List<Map<String, Object>>) vectors.get("scenarios");
        for (Map<String, Object> scenario : scenarios) {
            if ("sequential".equals(scenario.get("mode"))) {
                runReplicaScenario(scenario, replicas);
            }
        }
        List<CompletableFuture<Void>> runs = scenarios.stream()
                .filter(scenario -> "concurrent".equals(scenario.get("mode")))
                .map(scenario -> CompletableFuture.runAsync(() -> runReplicaScenario(scenario, replicas)))
                .toList();
        CompletableFuture.allOf(runs.toArray(CompletableFuture[]::new)).join();

        assertEquals(scenarios.size(), records.size());
        for (Map<String, Object> scenario : scenarios) {
            Map<String, Object> expected = (Map<String, Object>) scenario.get("expected");
            String traceId = String.valueOf(scenario.get("traceId"));
            AuditRecord record = records.stream()
                    .filter(candidate -> candidate.traceId().equals(traceId))
                    .findFirst().orElseThrow();
            assertEquals(expected.get("status"), record.status());
            assertEquals(expected.get("mcpCalls"), record.mcpCalls());
            String serialized = record.toJson();
            for (String rawValue : (List<String>) scenario.get("rawAuditValues")) {
                assertFalse(serialized.contains(rawValue), traceId + " audit leaked " + rawValue);
            }
        }
    }

    @SuppressWarnings("unchecked")
    private static void runReplicaScenario(
            Map<String, Object> scenario, Map<String, Replica> replicas) {
        Replica replica = replicas.get(String.valueOf(scenario.get("replica")));
        String traceId = String.valueOf(scenario.get("traceId"));
        String toolName = String.valueOf(scenario.get("tool"));
        List<Message> messages = new ArrayList<>();
        messages.add(Message.of("user", "Run " + scenario.get("id")));
        if (scenario.containsKey("toolResult")) {
            messages.add(Message.toolResult(
                    "result-" + traceId, String.valueOf(scenario.get("toolResult")), toolName, false));
        }

        GavioRequest request = GavioRequest.builder()
                .traceId(traceId)
                .model("mock")
                .provider(Provider.MOCK)
                .messages(messages)
                .tools(List.of(mcpTool((String) scenario.get("server"), toolName)))
                .build();
        InterceptorContext ctx = new InterceptorContext(traceId);
        replica.audit().before(request, ctx).join();
        GavioRequest filtered = replica.guard().before(request, ctx).join();
        Map<String, Object> expected = (Map<String, Object>) scenario.get("expected");
        boolean toolVisible = filtered.tools().stream()
                .anyMatch(tool -> Objects.equals(tool.get("name"), toolName));
        assertEquals(expected.get("toolVisible"), toolVisible, traceId + " tool visibility");

        if (scenario.containsKey("toolResult")) {
            String cleanResult = filtered.messages().stream()
                    .filter(message -> "tool".equals(message.role()))
                    .findFirst().orElseThrow().content();
            assertFalse(cleanResult.equals(scenario.get("toolResult")), traceId + " result was not redacted");
            for (String rawValue : (List<String>) scenario.get("rawAuditValues")) {
                assertFalse(cleanResult.contains(rawValue), traceId + " result retained " + rawValue);
            }
        }

        List<ToolCall> calls = List.of();
        if (!Boolean.FALSE.equals(scenario.get("includeToolCall"))) {
            calls = List.of(new ToolCall(
                    "call-" + traceId, toolName, (Map<String, Object>) scenario.get("arguments")));
        }
        GavioResponse response = GavioResponse.builder()
                .traceId(traceId).content("").model("mock").provider("mock")
                .toolCalls(calls).build();
        if ("blocked".equals(expected.get("status"))) {
            CompletionException error = assertThrows(
                    CompletionException.class, () -> replica.guard().after(response, ctx).join());
            assertTrue(error.getCause() instanceof McpGovernanceBlockedException);
            replica.audit().onError(error.getCause(), ctx);
        } else {
            GavioResponse governed = replica.guard().after(response, ctx).join();
            if (expected.containsKey("arguments")) {
                assertEquals(expected.get("arguments"), governed.toolCalls().get(0).arguments());
            }
            replica.audit().after(governed, ctx).join();
        }
    }

    private record Replica(McpGovernanceInterceptor guard, AuditInterceptor audit) {}
}
