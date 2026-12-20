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
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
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

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> cases() throws IOException {
        Object parsed = Json.parseObject(Files.readString(vectorFile())).get("cases");
        return (List<Map<String, Object>>) parsed;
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
        definition.put("mcp", Map.of("server", server));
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
}
