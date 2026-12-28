package io.gavio.providers.mistral;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.sun.net.httpserver.HttpServer;
import io.gavio.Gateway;
import io.gavio.CancellationToken;
import io.gavio.GavioException.MalformedToolCallException;
import io.gavio.GavioException.ConfigurationException;
import io.gavio.GavioException.ProviderCancelledException;
import io.gavio.GavioException.ProviderUnavailableException;
import io.gavio.GavioException.RateLimitException;
import io.gavio.GavioException.ResidencyPolicyBlockedException;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.json.Json;
import io.gavio.providers.StreamBuffer;
import io.gavio.toolcalling.ProviderCompletion;
import io.gavio.types.Message;
import io.gavio.types.Provider;
import io.gavio.types.ToolChoice;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.Test;

class MistralAdapterTest {
    private static final String TOKEN = "fixture-mistral-secret";

    @SuppressWarnings("unchecked")
    private static Map<String, Object> vectors() throws IOException {
        Path dir = Path.of("").toAbsolutePath();
        while (dir != null) {
            Path candidate = dir.resolve("test-vectors/provider-adapters/v4.1-fadp06-mistral.json");
            if (Files.isRegularFile(candidate)) return Json.parseObject(Files.readString(candidate));
            dir = dir.getParent();
        }
        throw new IllegalStateException("could not locate Mistral shared test vectors");
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> map(Object raw) { return (Map<String, Object>) raw; }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> list(Object raw) { return (List<Map<String, Object>>) raw; }

    private static GavioRequest request(String model) {
        return GavioRequest.builder().provider(Provider.MISTRAL).model(model)
                .message("system", "Use concise answers.").message("user", "Hello")
                .option("temperature", 0.2).option("maxTokens", 128).build();
    }

    private static MistralAdapter adapter(String baseUrl) {
        return MistralAdapter.builder().apiKey(TOKEN).baseUrl(baseUrl).timeoutSeconds(2).build();
    }

    @Test
    void resolvesThroughTheDefaultJavaProviderBuilder() {
        Gateway gateway = Gateway.builder().provider(Provider.MISTRAL).model("mistral-small-latest").build();
        assertEquals("mistral", gateway.providerName());
    }

    @Test
    void implementsSharedRequestResponseToolAndFinishReasonVectors() throws Exception {
        Map<String, Object> vector = vectors();
        String model = (String) map(vector.get("request")).get("model");
        assertEquals(vector.get("expectedRequest"), Json.parse(Json.write(MistralAdapter.toProviderPayload(request(model)))));
        Map<String, Object> toolCase = map(vector.get("toolRequest"));
        GavioRequest toolRequest = GavioRequest.builder().provider(Provider.MISTRAL)
                .model((String) toolCase.get("model"))
                .message("user", "What's the weather in Paris?")
                .option("temperature", 0.2).option("maxTokens", 128)
                .tools(list(toolCase.get("tools"))).toolChoice(ToolChoice.auto()).build();
        assertEquals(vector.get("expectedToolRequest"), Json.parse(Json.write(MistralAdapter.toProviderPayload(toolRequest))));

        ProviderCompletion completion = MistralAdapter.fromProviderResponse(map(vector.get("successResponse")));
        Map<String, Object> expected = map(vector.get("expectedResponse"));
        assertEquals(expected.get("content"), completion.content());
        assertEquals(expected.get("finishReason"), completion.finishReason().value());
        assertEquals(((Number) expected.get("promptTokens")).intValue(), completion.usage().promptTokens());
        assertEquals(((Number) expected.get("completionTokens")).intValue(), completion.usage().completionTokens());
        assertEquals(expected.get("modelVersion"), completion.modelVersion());

        ProviderCompletion toolCompletion = MistralAdapter.fromProviderResponse(map(vector.get("toolResponse")));
        assertEquals("get_weather", toolCompletion.toolCalls().get(0).name());
        assertEquals(Map.of("city", "Paris"), toolCompletion.toolCalls().get(0).arguments());
        for (Map<String, Object> testCase : list(vector.get("finishReasonCases"))) {
            Map<String, Object> raw = new LinkedHashMap<>(map(vector.get("successResponse")));
            List<Map<String, Object>> choices = new ArrayList<>(list(raw.get("choices")));
            Map<String, Object> choice = new LinkedHashMap<>(choices.get(0));
            choice.put("finish_reason", testCase.get("native"));
            choices.set(0, choice);
            raw.put("choices", choices);
            assertEquals(testCase.get("expected"), MistralAdapter.fromProviderResponse(raw).finishReason().value());
        }
        assertThrows(MalformedToolCallException.class, () -> MistralAdapter.fromProviderResponse(Map.of(
                "choices", List.of(Map.of("message", Map.of("tool_calls", List.of(
                        Map.of("function", Map.of("arguments", "{}")))))))));
    }

    @Test
    void sendsNativeHttpRequestAndPreservesUsageAndRequestId() throws Exception {
        Map<String, Object> vector = vectors();
        try (TestServer server = new TestServer(Json.write(vector.get("successResponse")), 200, false)) {
            GavioResponse response = adapter(server.baseUrl()).complete(request("mistral-small-latest")).join();
            assertEquals("Hello there.", response.content());
            assertEquals("provider-reported", response.metadata().get("usageBasis"));
            assertEquals("mistral-fixture-request", response.metadata().get("providerRequestId"));
            assertEquals("mistral", response.provider());
            assertEquals("Bearer " + TOKEN, server.auth.get());
            assertEquals("/v1/chat/completions", server.path.get());
        }
        try (TestServer server = new TestServer(Json.write(vector.get("missingUsageResponse")), 200, false)) {
            GavioResponse response = adapter(server.baseUrl()).complete(request("mistral-small-latest")).join();
            assertEquals("unknown", response.metadata().get("usageBasis"));
        }
    }

    @Test
    void streamsTextOverSseAndMarksUsageAsEstimated() throws Exception {
        Map<String, Object> vector = vectors();
        StringBuilder body = new StringBuilder();
        for (Object event : list(vector.get("streamEvents"))) body.append("data: ").append(Json.write(event)).append("\n\n");
        body.append("data: [DONE]\n\n");
        try (TestServer server = new TestServer(body.toString(), 200, true)) {
            MistralAdapter adapter = adapter(server.baseUrl());
            GavioRequest request = request("mistral-small-latest");
            String content = StreamBuffer.collect(adapter.stream(request)).join().text();
            assertEquals("Hello there.", content);
            assertTrue(server.body.get().contains("\"stream\":true"));
            assertEquals("Bearer " + TOKEN, server.auth.get());
            assertEquals("estimated-from-text", adapter.buildStreamResponse(request, content, System.nanoTime())
                    .metadata().get("usageBasis"));
        }
    }

    @Test
    void rejectsStreamedToolsBeforeDispatchAndHandlesErrors() throws Exception {
        Map<String, Object> vector = vectors();
        try (TestServer server = new TestServer("", 200, true)) {
            GavioRequest withTools = GavioRequest.builder().provider(Provider.MISTRAL)
                    .model("mistral-large-latest").message("user", "weather")
                    .tools(list(map(vector.get("toolRequest")).get("tools"))).toolChoice(ToolChoice.auto()).build();
            assertThrows(ConfigurationException.class, () -> adapter(server.baseUrl()).stream(withTools));
            assertEquals(0, server.dispatches.get());
        }
        try (TestServer server = new TestServer("{}", 429, false)) {
            assertInstanceOf(RateLimitException.class,
                    org.junit.jupiter.api.Assertions.assertThrows(java.util.concurrent.CompletionException.class,
                            () -> adapter(server.baseUrl()).complete(request("mistral-small-latest")).join()).getCause());
        }
    }

    @Test
    void declaresOnlyDocumentedRegionalHostsAndRejectsUnknownResidencyBeforeDispatch() throws Exception {
        assertThrows(ConfigurationException.class, () -> MistralAdapter.builder().apiKey(TOKEN).baseUrl("   ").build());
        assertTrue(MistralAdapter.builder().apiKey(TOKEN).build().endpointRegions().isEmpty());
        assertEquals("eu", MistralAdapter.builder().apiKey(TOKEN).region("eu").build().endpointRegions().get(0).jurisdiction());
        assertEquals("us", MistralAdapter.builder().apiKey(TOKEN).region("us").build().endpointRegions().get(0).jurisdiction());
        assertTrue(MistralAdapter.builder().apiKey(TOKEN).region("eu").baseUrl("http://localhost:9000/v1")
                .build().endpointRegions().isEmpty());
        assertThrows(ConfigurationException.class, () -> MistralAdapter.builder().apiKey(TOKEN)
                .region("eu").baseUrl("https://api.us.mistral.ai/v1").build());

        try (TestServer server = new TestServer("{}", 200, false)) {
            Gateway gateway = Gateway.builder().adapter(adapter(server.baseUrl())).model("mistral-small-latest").build();
            GavioRequest scoped = GavioRequest.builder().provider(Provider.MISTRAL).model("mistral-small-latest")
                    .message("user", "Hello").residency("eu").build();
            java.util.concurrent.CompletionException blocked = assertThrows(java.util.concurrent.CompletionException.class,
                    () -> gateway.complete(scoped).join());
            assertInstanceOf(ResidencyPolicyBlockedException.class, blocked.getCause());
            assertEquals(0, server.dispatches.get());
        }
        assertFalse(MistralAdapter.builder().apiKey("").build().healthCheck().join());
        CancellationToken token = new CancellationToken();
        token.cancel();
        GavioRequest cancelled = GavioRequest.builder().provider(Provider.MISTRAL).model("mistral-small-latest")
                .message("user", "Hello").cancellationToken(token).build();
        java.util.concurrent.CompletionException failure = assertThrows(java.util.concurrent.CompletionException.class,
                () -> MistralAdapter.builder().apiKey(TOKEN).build().complete(cancelled).join());
        assertFalse(assertInstanceOf(ProviderCancelledException.class, failure.getCause()).providerDispatched());
    }

    @Test
    void enforcesConfiguredRequestTimeout() throws Exception {
        try (TestServer server = new TestServer("{}", 200, false, 200)) {
            MistralAdapter slow = MistralAdapter.builder().apiKey(TOKEN).baseUrl(server.baseUrl())
                    .timeoutSeconds(0.05).build();
            java.util.concurrent.CompletionException failure = assertThrows(
                    java.util.concurrent.CompletionException.class,
                    () -> slow.complete(request("mistral-small-latest")).join());
            assertInstanceOf(ProviderUnavailableException.class, failure.getCause());
        }
    }

    private static final class TestServer implements AutoCloseable {
        private final HttpServer server;
        private final AtomicInteger dispatches = new AtomicInteger();
        private final AtomicReference<String> path = new AtomicReference<>("");
        private final AtomicReference<String> auth = new AtomicReference<>("");
        private final AtomicReference<String> body = new AtomicReference<>("");

        TestServer(String response, int status, boolean stream) throws IOException {
            this(response, status, stream, 0);
        }

        TestServer(String response, int status, boolean stream, long delayMillis) throws IOException {
            server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
            server.createContext("/v1/chat/completions", exchange -> {
                dispatches.incrementAndGet();
                path.set(exchange.getRequestURI().getPath());
                auth.set(exchange.getRequestHeaders().getFirst("Authorization"));
                body.set(new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8));
                exchange.getResponseHeaders().set("x-request-id", "mistral-fixture-request");
                exchange.getResponseHeaders().set("Content-Type", stream ? "text/event-stream" : "application/json");
                byte[] bytes = response.getBytes(StandardCharsets.UTF_8);
                if (delayMillis > 0) {
                    try {
                        Thread.sleep(delayMillis);
                    } catch (InterruptedException error) {
                        Thread.currentThread().interrupt();
                        exchange.close();
                        return;
                    }
                }
                exchange.sendResponseHeaders(status, bytes.length);
                exchange.getResponseBody().write(bytes);
                exchange.close();
            });
            server.start();
        }

        String baseUrl() { return "http://127.0.0.1:" + server.getAddress().getPort() + "/v1"; }
        @Override public void close() { server.stop(0); }
    }
}
