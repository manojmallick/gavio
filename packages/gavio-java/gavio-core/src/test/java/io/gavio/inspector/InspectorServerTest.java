package io.gavio.inspector;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import io.gavio.Gateway;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.json.Json;
import io.gavio.providers.MockProvider;
import io.gavio.providers.ProviderAdapter;
import io.gavio.types.Message;
import io.gavio.types.ToolCall;
import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;

/** Embedded inspector HTTP server (F-DX-09/F-DX-10): JSON API, UI, auth. */
class InspectorServerTest {

    private final HttpClient client = HttpClient.newHttpClient();
    private Gateway gateway;

    @AfterEach
    void stopServer() {
        if (gateway != null && gateway.inspector() != null) {
            gateway.inspector().stop();
        }
    }

    private String serve(InspectorConfig.Builder config) {
        return serve(new MockProvider(), config);
    }

    private String serve(ProviderAdapter adapter, InspectorConfig.Builder config) {
        gateway = Gateway.builder()
                .adapter(adapter)
                .model("mock")
                .inspect(config.enabled(true).port(0).build())
                .build();
        return "http://127.0.0.1:" + gateway.inspector().port();
    }

    private static ProviderAdapter toolCallingProvider() {
        return new ProviderAdapter() {
            @Override
            public String providerName() {
                return "mock";
            }

            @Override
            public CompletableFuture<GavioResponse> complete(GavioRequest request) {
                return CompletableFuture.completedFuture(GavioResponse.builder()
                        .traceId(request.traceId())
                        .content("")
                        .model(request.model())
                        .provider(providerName())
                        .toolCalls(List.of(new ToolCall(
                                "call_demo_1", "lookup_order", Map.of("orderId", "ORDER-47"))))
                        .build());
            }

            @Override
            public CompletableFuture<Boolean> healthCheck() {
                return CompletableFuture.completedFuture(true);
            }
        };
    }

    private HttpResponse<String> get(String url, String... headers) throws IOException, InterruptedException {
        HttpRequest.Builder req = HttpRequest.newBuilder(URI.create(url));
        for (int i = 0; i + 1 < headers.length; i += 2) {
            req.header(headers[i], headers[i + 1]);
        }
        return client.send(req.build(), HttpResponse.BodyHandlers.ofString());
    }

    @Test
    void servesHealthTracesDetailAndUi() throws Exception {
        String base = serve(InspectorConfig.builder().mode(CaptureMode.METADATA));
        String rootRunId = "run-http-inspector-test";
        InspectorOperationSpan operation = gateway.inspector().startOperation(
                new InspectorOperationSpan.Start(rootRunId, InspectorOperationSpan.Kind.MEMORY,
                        "context.lookup", null, null, null, null, "test-memory"));
        Map<String, Object> runningResponse = Json.parseObject(
                get(base + "/api/operations?rootRunId=" + rootRunId).body());
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> runningOperations = (List<Map<String, Object>>) (List<?>)
                (List<Object>) runningResponse.get("operations");
        assertEquals("running", runningOperations.get(0).get("status"));
        GavioResponse response = gateway.complete(GavioRequest.builder()
                .message("user", "ping")
                .metadata("runId", rootRunId)
                .build()).join();
        operation.finish(new InspectorOperationSpan.Finish(
                InspectorOperationSpan.Status.OK, null, 2, 7, false, null));
        InspectorOperationSpan failedTool = gateway.inspector().startOperation(
                new InspectorOperationSpan.Start(rootRunId, InspectorOperationSpan.Kind.TOOL,
                        "search_sources", response.traceId(), null, null, "call_demo_search", null));
        failedTool.finish(new InspectorOperationSpan.Finish(
                InspectorOperationSpan.Status.ERROR, "ProviderTimeout", null, null, null, null));
        InspectorOperationSpan blockedApproval = gateway.inspector().startOperation(
                new InspectorOperationSpan.Start(rootRunId, InspectorOperationSpan.Kind.APPROVAL,
                        "confirm_purchase"));
        blockedApproval.finish(new InspectorOperationSpan.Finish(
                InspectorOperationSpan.Status.BLOCKED, "ApprovalRequired", null, null, null, null));

        HttpResponse<String> health = get(base + "/api/health");
        assertEquals(200, health.statusCode());
        assertEquals("metadata", health.headers().firstValue("X-Gavio-Inspector-Mode").orElse(null));
        Map<String, Object> h = Json.parseObject(health.body());
        assertEquals("ok", h.get("status"));
        assertEquals("java", h.get("sdk"));
        assertEquals("metadata", h.get("mode"));

        Map<String, Object> list = Json.parseObject(get(base + "/api/traces").body());
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> traces = (List<Map<String, Object>>) (List<?>) (List<Object>) list.get("traces");
        assertEquals(1, traces.size());
        String traceId = (String) traces.get(0).get("traceId");
        assertNotNull(traceId);

        HttpResponse<String> detail = get(base + "/api/traces/" + traceId);
        assertEquals(200, detail.statusCode());
        Map<String, Object> d = Json.parseObject(detail.body());
        assertTrue(((List<?>) d.get("events")).size() > 0, "trace detail must include events");
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> events = (List<Map<String, Object>>) (List<?>) d.get("events");
        Map<String, Object> providerCall = events.stream()
                .filter(event -> "provider.call.end".equals(event.get("type")))
                .map(event -> (Map<String, Object>) event.get("data"))
                .findFirst()
                .orElseThrow();
        assertEquals("estimated-from-text", providerCall.get("usageBasis"));
        assertTrue(providerCall.containsKey("usage"));
        assertEquals(1L, ((Number) providerCall.get("attempt")).longValue());
        assertEquals(traceId + ":1", providerCall.get("attemptId"));
        assertEquals("mock-1", providerCall.get("modelVersion"));
        assertTrue(((Number) providerCall.get("durationUs")).longValue() >= 0);
        @SuppressWarnings("unchecked")
        Map<String, Object> assessment = (Map<String, Object>) providerCall.get("gavioCostAssessment");
        assertEquals("free", assessment.get("status"));

        Map<String, Object> operationRoots = Json.parseObject(get(base + "/api/operations").body());
        assertTrue(((List<?>) operationRoots.get("rootRunIds")).contains(rootRunId));
        Map<String, Object> operationResponse = Json.parseObject(
                get(base + "/api/operations?rootRunId=" + rootRunId).body());
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> operations = (List<Map<String, Object>>) (List<?>)
                (List<Object>) operationResponse.get("operations");
        assertEquals(3, operations.size());
        assertEquals("memory", operations.get(0).get("kind"));
        assertEquals("ok", operations.get(0).get("status"));
        assertEquals(2L, ((Number) operations.get(0).get("resultCount")).longValue());
        assertTrue(((Number) operations.get(0).get("durationUs")).longValue() >= 0);
        assertEquals("call_demo_search", operations.get(1).get("toolCallId"));
        assertEquals("error", operations.get(1).get("status"));
        assertEquals("ProviderTimeout", operations.get(1).get("errorType"));
        assertEquals("blocked", operations.get(2).get("status"));
        assertEquals("ApprovalRequired", operations.get(2).get("errorType"));

        assertEquals(404, get(base + "/api/traces/no-such-trace").statusCode());

        HttpResponse<String> ui = get(base + "/");
        assertEquals(200, ui.statusCode());
        assertTrue(ui.headers().firstValue("Content-Type").orElse("").contains("text/html"));
        assertTrue(ui.body().contains("Gavio Inspector"), "UI page must be served at /");
        assertTrue(ui.body().contains("Provider call diagnostics"));
        assertTrue(ui.body().contains("attempt / ID"));
        assertTrue(ui.body().contains("rate per unit"));
        assertTrue(ui.body().contains("Tool requests"));
        assertTrue(ui.body().contains("Your application executes tools"));
        assertTrue(ui.body().contains("Agent flow"));
        assertTrue(ui.body().contains("/api/operations?rootRunId="));
        assertTrue(ui.body().contains("FLOW_REFRESH_INTERVAL_MS = 1500"));
        assertTrue(ui.body().contains("startFlowRefresh"));
        assertTrue(ui.body().contains("stopFlowRefresh"));
        assertTrue(ui.body().contains("live updates"));

        Map<String, Object> pipeline = Json.parseObject(get(base + "/api/pipeline").body());
        assertEquals("mock", pipeline.get("provider"));
        assertTrue(pipeline.containsKey("interceptors"));
        assertTrue(pipeline.containsKey("lints"));
    }

    @Test
    void recordsModelToolRequestsWithIdsAndHashesWithoutArguments() throws Exception {
        String base = serve(toolCallingProvider(), InspectorConfig.builder().mode(CaptureMode.METADATA));
        GavioResponse response = gateway.complete(List.of(Message.of("user", "look up order"))).join();
        Map<String, Object> detail = Json.parseObject(get(base + "/api/traces/" + response.traceId()).body());
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> events = (List<Map<String, Object>>) (List<?>) detail.get("events");
        Map<String, Object> end = events.stream()
                .filter(event -> "trace.end".equals(event.get("type")))
                .map(event -> (Map<String, Object>) event.get("data"))
                .findFirst()
                .orElseThrow();
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> toolCalls = (List<Map<String, Object>>) end.get("toolCalls");

        assertEquals(1, toolCalls.size());
        assertEquals("call_demo_1", toolCalls.get(0).get("toolCallId"));
        assertEquals("lookup_order", toolCalls.get(0).get("name"));
        assertTrue(String.valueOf(toolCalls.get(0).get("argumentsHash")).matches("[a-f0-9]{64}"));
        assertFalse(Json.write(end).contains("ORDER-47"));
    }

    @Test
    void requiresBearerTokenWhenConfigured() throws Exception {
        String base = serve(InspectorConfig.builder().mode(CaptureMode.METADATA).authToken("hunter2"));
        assertEquals(401, get(base + "/api/health").statusCode());
        assertEquals(200, get(base + "/api/health", "Authorization", "Bearer hunter2").statusCode());
        assertEquals(401, get(base + "/api/health", "Authorization", "Bearer wrong").statusCode());
    }

    @Test
    void costReconciliationEndpointReportsAttemptAssessmentAndBillingLimit() throws Exception {
        String base = serve(InspectorConfig.builder().mode(CaptureMode.METADATA));
        gateway.complete(List.of(Message.of("user", "offline"))).join();
        @SuppressWarnings("unchecked")
        Map<String, Object> traces = Json.parseObject(get(base + "/api/traces").body());
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> rows = (List<Map<String, Object>>) (List<?>) traces.get("traces");
        String traceId = String.valueOf(rows.get(0).get("traceId"));
        Map<String, Object> report = Json.parseObject(
                get(base + "/api/cost-reconciliation?taskId=" + traceId).body());
        assertEquals("gavio.cost-reconciliation.v1", report.get("schemaVersion"));
        assertEquals("complete", report.get("coverage"), report.toString());
        assertEquals(1L, ((Number) report.get("providerAttempts")).longValue());
        assertEquals("0.000000000000", report.get("knownModeledSubtotalUsd"));
        assertEquals("unavailable", report.get("independentBillStatus"));
    }
}
