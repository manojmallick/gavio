package io.gavio.providers.bedrock;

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
import io.gavio.residency.ResidencyPolicy;
import io.gavio.types.EndpointRegion;
import io.gavio.types.Message;
import io.gavio.types.Provider;
import io.gavio.types.ResidencyRequirement;
import io.gavio.types.ToolChoice;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.Test;

class BedrockAdapterTest {
    private static final String TOKEN = "fixture-bedrock-secret";

    private static Path vectorFile() {
        Path dir = Path.of("").toAbsolutePath();
        while (dir != null) {
            Path candidate = dir.resolve("test-vectors/provider-adapters/v4.1-fadp04-bedrock.json");
            if (Files.isRegularFile(candidate)) return candidate;
            dir = dir.getParent();
        }
        throw new IllegalStateException("could not locate Bedrock shared test vectors");
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> vectors() throws IOException {
        return Json.parseObject(Files.readString(vectorFile()));
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> map(Object raw) {
        return (Map<String, Object>) raw;
    }

    private static BedrockAdapter adapter(String baseUrl) {
        return BedrockAdapter.builder().bearerToken(TOKEN).region("eu-west-1")
                .baseUrl(baseUrl).timeoutSeconds(2).build();
    }

    private static GavioRequest request(String model) {
        return GavioRequest.builder().provider(Provider.BEDROCK).model(model)
                .message("user", "Hello").build();
    }

    private static TestServer server(String body, int status, long delayMs) throws IOException {
        return new TestServer(body, status, delayMs);
    }

    @Test
    void implementsSharedSuccessAndRequestVectorsAndKeepsRequestId() throws Exception {
        Map<String, Object> vectors = vectors();
        Map<String, Object> requestVector = map(vectors.get("request"));
        GavioRequest fixtureRequest = GavioRequest.builder()
                .provider(Provider.BEDROCK)
                .model((String) requestVector.get("model"))
                .message("system", "Use concise answers.")
                .message("user", "Hello")
                .option("temperature", 0.2)
                .option("maxTokens", 128)
                .build();
        assertEquals(vectors.get("expectedRequest"), Json.parse(Json.write(BedrockAdapter.toProviderPayload(fixtureRequest))));

        try (TestServer server = server(Json.write(vectors.get("successResponse")), 200, 0)) {
            GavioResponse response = adapter(server.baseUrl()).complete(request((String) requestVector.get("model"))).join();
            Map<String, Object> expected = map(vectors.get("expectedResponse"));
            assertEquals(expected.get("content"), response.content());
            assertEquals(expected.get("finishReason"), response.finishReason().value());
            assertEquals(((Number) expected.get("promptTokens")).intValue(), response.usage().promptTokens());
            assertEquals(((Number) expected.get("completionTokens")).intValue(), response.usage().completionTokens());
            assertEquals("provider-reported", response.metadata().get("usageBasis"));
            assertEquals("bedrock-fixture-id", response.metadata().get("providerRequestId"));
            assertEquals("Bearer " + TOKEN, server.auth.get());
            assertTrue(server.path.get().contains("%3A0"));
        }
    }

    @Test
    void mapsSharedToolRequestAndResponseVectors() throws Exception {
        Map<String, Object> vectors = vectors();
        Map<String, Object> toolCase = map(vectors.get("toolRequest"));
        List<Map<String, Object>> tools = (List<Map<String, Object>>) toolCase.get("tools");
        GavioRequest toolRequest = GavioRequest.builder()
                .provider(Provider.BEDROCK)
                .model((String) toolCase.get("model"))
                .message("user", "Find the weather.")
                .message(Message.assistantToolCalls("", List.of(
                        new io.gavio.types.ToolCall("call-weather", "get_weather", Map.of("city", "Paris")))))
                .message(Message.toolResult("call-weather", "18 C", "get_weather", false))
                .tools(tools)
                .toolChoice(ToolChoice.auto())
                .build();
        assertEquals(vectors.get("expectedToolRequest"), Json.parse(Json.write(BedrockAdapter.toProviderPayload(toolRequest))));

        Map<String, Object> completion = BedrockAdapter.fromProviderResponse(map(vectors.get("toolResponse"))).toWire();
        Map<String, Object> expected = map(vectors.get("expectedToolResponse"));
        assertEquals(expected.get("content"), completion.get("content"));
        assertEquals(expected.get("toolCalls"), completion.get("toolCalls"));
        assertEquals(expected.get("finishReason"), completion.get("finishReason"));
    }

    @Test
    void mapsEverySharedNativeFinishReason() throws Exception {
        Map<String, Object> base = map(vectors().get("successResponse"));
        for (Object raw : (List<?>) vectors().get("finishReasonCases")) {
            Map<String, Object> testCase = map(raw);
            Map<String, Object> response = new java.util.LinkedHashMap<>(base);
            response.put("stopReason", testCase.get("native"));
            assertEquals(testCase.get("expected"),
                    BedrockAdapter.fromProviderResponse(response).toWire().get("finishReason"));
        }
    }

    @Test
    void marksMissingUsageUnknown() throws Exception {
        try (TestServer server = server(Json.write(vectors().get("missingUsageResponse")), 200, 0)) {
            GavioResponse response = adapter(server.baseUrl()).complete(request("anthropic.claude-test")).join();
            assertEquals("unknown", response.metadata().get("usageBasis"));
            assertEquals("unknown", map(response.metadata().get("gavioCostAssessment")).get("status"));
            assertEquals(null, map(response.metadata().get("gavioCostAssessment")).get("amountUsd"));
        }
    }

    @Test
    void appliesModelAwareResidencyAndBlocksGlobalBeforeDispatch() throws Exception {
        for (Object raw : (List<?>) vectors().get("regionCases")) {
            Map<String, Object> testCase = map(raw);
            BedrockAdapter current = BedrockAdapter.builder().bearerToken(TOKEN)
                    .region((String) testCase.get("region")).build();
            List<EndpointRegion> regions = current.requestEndpointRegions(request((String) testCase.get("model"))).orElseThrow();
            List<Map<String, String>> actual = regions.stream().map(EndpointRegion::toMap).toList();
            assertEquals(testCase.get("endpointRegions"), actual);
            assertEquals(testCase.get("euAllowed"), ResidencyPolicy.evaluate(ResidencyRequirement.eu(), regions).allowed());
            assertEquals(testCase.get("exactEuWest1Allowed"),
                    ResidencyPolicy.evaluate(ResidencyRequirement.region("eu-west-1"), regions).allowed());
        }
        BedrockAdapter customEndpoint = BedrockAdapter.builder().bearerToken(TOKEN)
                .region("eu-west-1").baseUrl("https://proxy.invalid").build();
        assertTrue(customEndpoint.requestEndpointRegions(request("anthropic.claude-test")).orElseThrow().isEmpty());

        String mismatchedArn = "arn:aws:bedrock:us-east-1:123456789012:foundation-model/anthropic.claude-test";
        assertTrue(BedrockAdapter.builder().bearerToken(TOKEN).region("eu-west-1").build()
                .requestEndpointRegions(request(mismatchedArn)).orElseThrow().isEmpty());
        try (TestServer server = server(Json.write(vectors().get("successResponse")), 200, 0)) {
            CompletionException mismatch = assertThrows(CompletionException.class,
                    () -> adapter(server.baseUrl()).complete(request(mismatchedArn)).join());
            assertInstanceOf(GavioException.ConfigurationException.class, mismatch.getCause());
            assertEquals(0, server.dispatches.get());
        }
        try (TestServer server = server(Json.write(vectors().get("successResponse")), 200, 0)) {
            Gateway gateway = Gateway.builder().adapter(adapter(server.baseUrl()))
                    .model("global.anthropic.claude-test").build();
            GavioRequest scoped = GavioRequest.builder().provider(Provider.BEDROCK)
                    .model("global.anthropic.claude-test").message("user", "Hello")
                    .residency("eu").build();
            CompletionException failure = assertThrows(CompletionException.class,
                    () -> gateway.complete(scoped).join());
            GavioException.ResidencyPolicyBlockedException blocked = assertInstanceOf(
                    GavioException.ResidencyPolicyBlockedException.class, failure.getCause());
            assertTrue(blocked.endpointRegions().isEmpty());
            assertEquals(0, server.dispatches.get());
        }
    }

    @Test
    void requiresTokenRegionAndExplicitModelAndRegistersAdapter() {
        assertEquals("bedrock", Gateway.builder().provider(Provider.BEDROCK)
                .model("anthropic.claude-test").build().providerName());
        assertThrows(GavioException.ConfigurationException.class,
                () -> Gateway.builder().provider(Provider.BEDROCK).build());
        assertThrows(GavioException.ConfigurationException.class,
                () -> BedrockAdapter.builder().region("eu-west-1").build().headers());
        assertThrows(GavioException.ConfigurationException.class,
                () -> BedrockAdapter.builder().bearerToken(TOKEN).build().headers());
    }

    @Test
    void rejectsUnsupportedContentBeforeDispatch() throws Exception {
        try (TestServer server = server(Json.write(vectors().get("successResponse")), 200, 0)) {
            BedrockAdapter current = adapter(server.baseUrl());
            GavioRequest withImage = GavioRequest.builder().provider(Provider.BEDROCK)
                    .model("anthropic.claude-test").message("user", "Hello")
                    .image(new byte[] {1}).build();
            CompletionException image = assertThrows(CompletionException.class, () -> current.complete(withImage).join());
            assertInstanceOf(GavioException.ConfigurationException.class, image.getCause());
            assertThrows(GavioException.ProviderException.class,
                    () -> current.stream(request("anthropic.claude-test")));
            assertEquals(0, server.dispatches.get());
        }
    }

    @Test
    void rejectsPromptManagementArnBeforeDispatch() throws Exception {
        String promptArn = "arn:aws:bedrock:eu-west-1:123456789012:prompt/ABCDEFGHIJ:1";
        assertThrows(GavioException.ConfigurationException.class,
                () -> BedrockAdapter.toProviderPayload(request(promptArn)));
        try (TestServer server = server(Json.write(vectors().get("successResponse")), 200, 0)) {
            CompletionException failure = assertThrows(CompletionException.class,
                    () -> adapter(server.baseUrl()).complete(request(promptArn)).join());
            assertInstanceOf(GavioException.ConfigurationException.class, failure.getCause());
            assertEquals(0, server.dispatches.get());
        }
    }

    @Test
    void mapsHttpErrorsWithoutEchoingProviderBodyOrBearerToken() throws Exception {
        for (int status : List.of(401, 403, 429, 500)) {
            try (TestServer server = server("{\"message\":\"" + TOKEN + "\"}", status, 0)) {
                CompletionException failure = assertThrows(CompletionException.class,
                        () -> adapter(server.baseUrl()).complete(request("anthropic.claude-test")).join());
                assertFalse(failure.getMessage().contains(TOKEN));
                assertEquals("bedrock-fixture-id", ((GavioException.ProviderException) failure.getCause()).providerRequestId());
                if (status == 429) assertInstanceOf(GavioException.RateLimitException.class, failure.getCause());
                if (status == 500) assertInstanceOf(GavioException.ServerException.class, failure.getCause());
            }
        }
    }

    @Test
    void handlesTimeoutAndCancellationWithDispatchState() throws Exception {
        try (TestServer server = server(Json.write(vectors().get("successResponse")), 200, 200)) {
            CompletionException failure = assertThrows(CompletionException.class,
                    () -> BedrockAdapter.builder().bearerToken(TOKEN).region("eu-west-1")
                            .baseUrl(server.baseUrl()).timeoutSeconds(0.02).build()
                            .complete(request("anthropic.claude-test")).join());
            assertInstanceOf(GavioException.TimeoutException.class, failure.getCause());
        }
        try (TestServer server = server(Json.write(vectors().get("successResponse")), 200, 200)) {
            CancellationToken token = new CancellationToken();
            CompletableFuture<GavioResponse> pending = adapter(server.baseUrl()).complete(
                    GavioRequest.builder().provider(Provider.BEDROCK).model("anthropic.claude-test")
                            .message("user", "Hello").cancellationToken(token).build());
            assertTrue(server.dispatched.await(1, TimeUnit.SECONDS));
            token.cancel();
            CompletionException failure = assertThrows(CompletionException.class, pending::join);
            GavioException.ProviderCancelledException cancelled = assertInstanceOf(
                    GavioException.ProviderCancelledException.class, failure.getCause());
            assertTrue(cancelled.providerDispatched());
        }
    }

    private static final class TestServer implements AutoCloseable {
        private final HttpServer server;
        private final AtomicReference<String> auth = new AtomicReference<>("");
        private final AtomicReference<String> path = new AtomicReference<>("");
        private final AtomicInteger dispatches = new AtomicInteger();
        private final CountDownLatch dispatched = new CountDownLatch(1);

        private TestServer(String body, int status, long delayMs) throws IOException {
            server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
            server.createContext("/", exchange -> {
                dispatches.incrementAndGet();
                dispatched.countDown();
                auth.set(exchange.getRequestHeaders().getFirst("Authorization"));
                path.set(exchange.getRequestURI().toString());
                exchange.getRequestBody().readAllBytes();
                if (delayMs > 0) {
                    try {
                        Thread.sleep(delayMs);
                    } catch (InterruptedException interrupted) {
                        Thread.currentThread().interrupt();
                    }
                }
                byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
                exchange.getResponseHeaders().add("x-amzn-requestid", "bedrock-fixture-id");
                exchange.getResponseHeaders().add("Content-Type", "application/json");
                exchange.sendResponseHeaders(status, bytes.length);
                try {
                    exchange.getResponseBody().write(bytes);
                } catch (IOException ignored) {
                    // Best-effort cancellation can close a local client socket mid-response.
                } finally {
                    exchange.close();
                }
            });
            server.start();
        }

        private String baseUrl() {
            return "http://127.0.0.1:" + server.getAddress().getPort();
        }

        @Override
        public void close() {
            server.stop(0);
        }
    }
}
