package io.gavio.providers.selfhosted;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.sun.net.httpserver.HttpServer;
import io.gavio.CancellationToken;
import io.gavio.Gateway;
import io.gavio.GavioException;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.json.Json;
import io.gavio.providers.StreamBuffer;
import io.gavio.toolcalling.ProviderCompletion;
import io.gavio.types.EndpointRegion;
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
import java.util.concurrent.CompletionException;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.Test;

class SelfHostedAdapterTest {
    private static final String TOKEN = "fixture-self-hosted-secret";

    @SuppressWarnings("unchecked")
    private static Map<String, Object> vectors() throws IOException {
        Path dir = Path.of("").toAbsolutePath();
        while (dir != null) {
            Path candidate = dir.resolve("test-vectors/provider-adapters/v4.1-fadp07-self-hosted.json");
            if (Files.isRegularFile(candidate)) return Json.parseObject(Files.readString(candidate));
            dir = dir.getParent();
        }
        throw new IllegalStateException("could not locate self-hosted shared test vectors");
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> map(Object raw) { return (Map<String, Object>) raw; }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> list(Object raw) { return (List<Map<String, Object>>) raw; }

    private static GavioRequest request(Provider provider) {
        return GavioRequest.builder().provider(provider).model("fixture-chat-model")
                .message("system", "Use concise answers.").message("user", "Hello")
                .option("temperature", 0.2).option("maxTokens", 128).build();
    }

    private static GavioRequest toolRequest(Provider provider, Map<String, Object> vector) {
        return GavioRequest.builder().provider(provider).model("fixture-chat-model")
                .message("user", "What's the weather in Paris?")
                .option("temperature", 0.2).option("maxTokens", 128)
                .tools(list(vector.get("tools"))).toolChoice(ToolChoice.auto()).build();
    }

    private static SelfHostedAdapter adapter(Provider provider, String baseUrl) {
        return provider == Provider.VLLM
                ? VllmAdapter.builder().apiKey(TOKEN).baseUrl(baseUrl).timeoutSeconds(2).build()
                : TgiAdapter.builder().apiKey(TOKEN).baseUrl(baseUrl).timeoutSeconds(2).build();
    }

    @Test
    void registersBothProviderIdentitiesThroughTheDefaultBuilder() {
        assertEquals("vllm", Gateway.builder().provider(Provider.VLLM).model("fixture-chat-model").build().providerName());
        assertEquals("tgi", Gateway.builder().provider(Provider.TGI).model("fixture-chat-model").build().providerName());
    }

    @Test
    void implementsSharedRequestResponseToolAndFinishReasonVectors() throws Exception {
        Map<String, Object> vector = vectors();
        for (Provider provider : List.of(Provider.VLLM, Provider.TGI)) {
            assertEquals(vector.get("expectedRequest"), Json.parse(Json.write(SelfHostedAdapter.toProviderPayload(request(provider)))));
            assertEquals(vector.get("expectedToolRequest"), Json.parse(Json.write(SelfHostedAdapter.toProviderPayload(
                    toolRequest(provider, map(vector.get("toolRequest")))))));
            ProviderCompletion completion = SelfHostedAdapter.fromProviderResponse(map(vector.get("successResponse")));
            Map<String, Object> expected = map(vector.get("expectedResponse"));
            assertEquals(expected.get("content"), completion.content());
            assertEquals(expected.get("finishReason"), completion.finishReason().value());
            assertEquals(((Number) expected.get("promptTokens")).intValue(), completion.usage().promptTokens());
            assertEquals(((Number) expected.get("completionTokens")).intValue(), completion.usage().completionTokens());
            assertEquals(expected.get("modelVersion"), completion.modelVersion());
            ProviderCompletion tool = SelfHostedAdapter.fromProviderResponse(map(vector.get("toolResponse")));
            assertEquals("get_weather", tool.toolCalls().get(0).name());
            assertEquals(Map.of("city", "Paris"), tool.toolCalls().get(0).arguments());
            for (Map<String, Object> testCase : list(vector.get("finishReasonCases"))) {
                Map<String, Object> raw = new LinkedHashMap<>(map(vector.get("successResponse")));
                List<Map<String, Object>> choices = new ArrayList<>(list(raw.get("choices")));
                Map<String, Object> choice = new LinkedHashMap<>(choices.get(0));
                choice.put("finish_reason", testCase.get("native"));
                choices.set(0, choice);
                raw.put("choices", choices);
                assertEquals(testCase.get("expected"), SelfHostedAdapter.fromProviderResponse(raw).finishReason().value());
            }
            assertThrows(GavioException.MalformedToolCallException.class,
                    () -> SelfHostedAdapter.fromProviderResponse(Map.of("choices", List.of(Map.of("message",
                            Map.of("tool_calls", List.of(Map.of("function", Map.of("arguments", "{}")))))))));
        }
    }

    @Test
    void sendsCompatibleRequestsAndMarksMissingUsageUnknown() throws Exception {
        Map<String, Object> vector = vectors();
        for (Provider provider : List.of(Provider.VLLM, Provider.TGI)) {
            try (TestServer server = new TestServer(Json.write(vector.get("successResponse")), 200, false, 0, 200)) {
                GavioResponse response = adapter(provider, server.baseUrl()).complete(request(provider)).join();
                assertEquals("Hello there.", response.content());
                assertEquals("provider-reported", response.metadata().get("usageBasis"));
                assertEquals("self-hosted-fixture-request", response.metadata().get("providerRequestId"));
                assertEquals("Bearer " + TOKEN, server.auth.get());
                assertEquals("/v1/chat/completions", server.path.get());
                assertFalse(String.valueOf(server.connection.get()).toLowerCase().contains("upgrade"));
            }
            try (TestServer server = new TestServer(Json.write(vector.get("missingUsageResponse")), 200, false, 0, 200)) {
                GavioResponse response = adapter(provider, server.baseUrl()).complete(request(provider)).join();
                assertEquals("unknown", response.metadata().get("usageBasis"));
                assertEquals("provider-usage-unavailable", map(response.metadata().get("gavioCostAssessment")).get("reason"));
            }
        }
    }

    @Test
    void supportsTextStreamingAndRejectsToolStreamingBeforeDispatch() throws Exception {
        Map<String, Object> vector = vectors();
        StringBuilder sse = new StringBuilder();
        for (Object event : list(vector.get("streamEvents"))) sse.append("data: ").append(Json.write(event)).append("\n\n");
        sse.append("data: [DONE]\n\n");
        for (Provider provider : List.of(Provider.VLLM, Provider.TGI)) {
            try (TestServer server = new TestServer(sse.toString(), 200, true, 0, 200)) {
                SelfHostedAdapter adapter = adapter(provider, server.baseUrl());
                GavioRequest request = request(provider);
                String content = StreamBuffer.collect(adapter.stream(request)).join().text();
                assertEquals(vector.get("expectedStream") instanceof Map<?, ?> expected ? expected.get("content") : "", content);
                assertTrue(server.body.get().contains("\"stream\":true"));
                assertEquals("Bearer " + TOKEN, server.auth.get());
                assertEquals("estimated-from-text", adapter.buildStreamResponse(request, content, System.nanoTime())
                        .metadata().get("usageBasis"));
            }
            try (TestServer server = new TestServer("", 200, true, 0, 200)) {
                assertThrows(GavioException.ConfigurationException.class,
                        () -> adapter(provider, server.baseUrl()).stream(toolRequest(provider, map(vector.get("toolRequest")))));
                assertEquals(0, server.dispatches.get());
            }
        }
    }

    @Test
    void permitsLocalNoKeyUsesRealHealthAndAppliesExplicitRegionOnly() throws Exception {
        for (Provider provider : List.of(Provider.VLLM, Provider.TGI)) {
            try (TestServer server = new TestServer("{}", 200, false, 0, 200)) {
                SelfHostedAdapter adapter = provider == Provider.VLLM
                        ? VllmAdapter.builder().apiKey("").baseUrl(server.baseUrl()).build()
                        : TgiAdapter.builder().apiKey("").baseUrl(server.baseUrl()).build();
                assertTrue(adapter.healthCheck().join());
                assertEquals("/health", server.path.get());
                assertTrue(server.auth.get() == null || server.auth.get().isEmpty());
                adapter.complete(request(provider)).join();
                assertTrue(server.auth.get() == null || server.auth.get().isEmpty());
                assertTrue(adapter.endpointRegions().isEmpty());
            }
        }
        List<EndpointRegion> declaration = List.of(new EndpointRegion("corp:eu-west-1", "eu"));
        assertEquals(declaration, VllmAdapter.builder().endpointRegions(declaration).build().endpointRegions());
        assertEquals(declaration, TgiAdapter.builder().endpointRegions(declaration).build().endpointRegions());
        assertThrows(GavioException.ConfigurationException.class, () -> VllmAdapter.builder().baseUrl(" ").build());
        assertThrows(GavioException.ConfigurationException.class, () -> TgiAdapter.builder().timeoutSeconds(0).build());
        try (TestServer server = new TestServer("{}", 200, false, 0, 503)) {
            assertFalse(VllmAdapter.builder().apiKey("").baseUrl(server.baseUrl()).build().healthCheck().join());
        }
    }

    @Test
    void mapsErrorsTimeoutAndCancellationWithoutHidingDispatchedSpend() throws Exception {
        for (Provider provider : List.of(Provider.VLLM, Provider.TGI)) {
            for (int status : List.of(401, 429, 500)) {
                try (TestServer server = new TestServer("{}", status, false, 0, 200)) {
                    CompletionException failure = assertThrows(CompletionException.class,
                            () -> adapter(provider, server.baseUrl()).complete(request(provider)).join());
                    if (status == 429) assertInstanceOf(GavioException.RateLimitException.class, failure.getCause());
                    else if (status == 500) assertInstanceOf(GavioException.ServerException.class, failure.getCause());
                    else assertInstanceOf(GavioException.ProviderUnavailableException.class, failure.getCause());
                }
            }
            try (TestServer server = new TestServer("{}", 200, false, 200, 200)) {
                CompletionException failure = assertThrows(CompletionException.class,
                        () -> VllmAdapter.builder().apiKey(TOKEN).baseUrl(server.baseUrl()).timeoutSeconds(0.05)
                                .build().complete(request(provider)).join());
                assertInstanceOf(GavioException.ProviderUnavailableException.class, failure.getCause());
            }
            CancellationToken cancellation = new CancellationToken();
            cancellation.cancel();
            try (TestServer server = new TestServer("{}", 200, false, 0, 200)) {
                GavioRequest cancelled = GavioRequest.builder().provider(provider).model("fixture-chat-model")
                        .message("user", "Hello").cancellationToken(cancellation).build();
                CompletionException failure = assertThrows(CompletionException.class,
                        () -> adapter(provider, server.baseUrl()).complete(cancelled).join());
                assertFalse(assertInstanceOf(GavioException.ProviderCancelledException.class,
                        failure.getCause()).providerDispatched());
                assertEquals(0, server.dispatches.get());
            }
        }
    }

    private static final class TestServer implements AutoCloseable {
        private final HttpServer server;
        private final AtomicInteger dispatches = new AtomicInteger();
        private final AtomicReference<String> path = new AtomicReference<>("");
        private final AtomicReference<String> auth = new AtomicReference<>("");
        private final AtomicReference<String> body = new AtomicReference<>("");
        private final AtomicReference<String> connection = new AtomicReference<>();

        TestServer(String response, int status, boolean stream, long delayMillis, int healthStatus) throws IOException {
            server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
            server.createContext("/v1/chat/completions", exchange -> {
                dispatches.incrementAndGet();
                path.set(exchange.getRequestURI().getPath());
                auth.set(exchange.getRequestHeaders().getFirst("Authorization"));
                connection.set(exchange.getRequestHeaders().getFirst("Connection"));
                body.set(new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8));
                exchange.getResponseHeaders().set("x-request-id", "self-hosted-fixture-request");
                exchange.getResponseHeaders().set("Content-Type", stream ? "text/event-stream" : "application/json");
                byte[] bytes = response.getBytes(StandardCharsets.UTF_8);
                if (delayMillis > 0) {
                    try { Thread.sleep(delayMillis); }
                    catch (InterruptedException error) { Thread.currentThread().interrupt(); exchange.close(); return; }
                }
                exchange.sendResponseHeaders(status, bytes.length);
                exchange.getResponseBody().write(bytes);
                exchange.close();
            });
            server.createContext("/health", exchange -> {
                path.set(exchange.getRequestURI().getPath());
                auth.set(exchange.getRequestHeaders().getFirst("Authorization"));
                exchange.sendResponseHeaders(healthStatus, -1);
                exchange.close();
            });
            server.start();
        }

        String baseUrl() { return "http://127.0.0.1:" + server.getAddress().getPort() + "/v1"; }
        @Override public void close() { server.stop(0); }
    }
}
