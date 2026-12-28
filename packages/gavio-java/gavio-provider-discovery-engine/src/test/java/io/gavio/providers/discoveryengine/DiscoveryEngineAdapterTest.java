package io.gavio.providers.discoveryengine;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import io.gavio.Gateway;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.json.Json;
import io.gavio.types.Provider;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicReference;
import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.Test;

class DiscoveryEngineAdapterTest {

    @Test
    void providerRegistryAndDefaultModel() {
        Gateway gateway = Gateway.builder().provider(Provider.DISCOVERY_ENGINE).build();
        assertEquals("discovery_engine", gateway.providerName());
        assertEquals("discovery_engine", gateway.model());
    }

    @Test
    void resolvesConfigurationAndHealthCheck() {
        DiscoveryEngineAdapter adapter = DiscoveryEngineAdapter.builder()
                .projectId("my-project")
                .engineId("my-engine")
                .accessToken("token-123")
                .build();
        assertEquals("discovery_engine", adapter.providerName());
        assertTrue(adapter.healthCheck().join());
        assertEquals(
                "https://discoveryengine.googleapis.com/v1/projects/my-project"
                        + "/locations/global/collections/default_collection/engines/my-engine"
                        + "/servingConfigs/default_search:answer",
                adapter.url());
        assertEquals("Bearer token-123", adapter.headers().get("Authorization"));
        assertEquals("my-project", adapter.headers().get("X-Goog-User-Project"));
        assertFalse(DiscoveryEngineAdapter.builder()
                .projectId("my-project")
                .engineId("my-engine")
                .accessToken("")
                .build()
                .healthCheck()
                .join());
    }

    @Test
    void matchesSharedRequestAndResponseVectors() throws IOException {
        Map<String, Object> vectors = loadVectors();
        for (Object rawCase : list(vectors.get("requestCases"))) {
            Map<?, ?> testCase = map(rawCase);
            Map<?, ?> options = map(testCase.get("options"));
            GavioRequest request = requestFrom(testCase);
            Map<String, Object> actual = DiscoveryEngineAdapter.toProviderPayload(
                    request,
                    String.valueOf(options.get("mode")),
                    Boolean.TRUE.equals(options.get("includeCitations")),
                    Boolean.TRUE.equals(options.get("ignoreAdversarialQuery")),
                    ((Number) options.get("pageSize")).intValue());
            assertEquals(
                    Json.parse(Json.write(testCase.get("expectedPayload"))),
                    Json.parse(Json.write(actual)),
                    String.valueOf(testCase.get("id")));
        }

        for (Object rawCase : list(vectors.get("responseCases"))) {
            Map<?, ?> testCase = map(rawCase);
            Map<String, Object> payload = stringMap(testCase.get("payload"));
            var completion = DiscoveryEngineAdapter.fromProviderResponse(
                    payload, String.valueOf(testCase.get("promptText")));
            assertEquals(testCase.get("expectedContent"), completion.content());
            assertEquals("estimated-from-text", completion.usageBasis());
            assertEquals(
                    Json.parse(Json.write(testCase.get("expectedGrounding"))),
                    Json.parse(Json.write(DiscoveryEngineAdapter.extractGroundingMetadata(payload))));
        }
    }

    @Test
    void postsAnswerAndAddsGroundingMetadata() throws IOException {
        AtomicReference<String> requestBody = new AtomicReference<>();
        AtomicReference<String> authorization = new AtomicReference<>();
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext(
                "/v1/projects/project/locations/global/collections/default_collection"
                        + "/engines/engine/servingConfigs/default_search:answer",
                exchange -> {
                    requestBody.set(new String(
                            exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8));
                    authorization.set(exchange.getRequestHeaders().getFirst("Authorization"));
                    byte[] body = """
                            {"answer":{"state":"SUCCEEDED","answerText":"Grounded answer.","citations":[],"references":[]}}
                            """.getBytes(StandardCharsets.UTF_8);
                    exchange.getResponseHeaders().add("Content-Type", "application/json");
                    exchange.sendResponseHeaders(200, body.length);
                    exchange.getResponseBody().write(body);
                    exchange.close();
                });
        server.start();
        try {
            String baseUrl = "http://127.0.0.1:" + server.getAddress().getPort();
            DiscoveryEngineAdapter adapter = DiscoveryEngineAdapter.builder()
                    .projectId("project")
                    .engineId("engine")
                    .tokenProvider(() -> "token-123")
                    .baseUrl(baseUrl)
                    .build();
            GavioRequest request = GavioRequest.builder()
                    .provider(Provider.DISCOVERY_ENGINE)
                    .model("discovery_engine")
                    .message("user", "What is the answer?")
                    .build();

            GavioResponse response = adapter.complete(request).join();

            assertEquals("Bearer token-123", authorization.get());
            assertEquals(
                    DiscoveryEngineAdapter.toProviderPayload(request),
                    Json.parseObject(requestBody.get()));
            assertEquals("Grounded answer.", response.content());
            assertEquals("discovery_engine", response.provider());
            assertEquals("estimated-from-text", response.metadata().get("usageBasis"));
            assertEquals("unknown", map(response.metadata().get("gavioCostAssessment")).get("status"));
            assertEquals("answer", map(response.metadata().get("grounding")).get("mode"));
        } finally {
            server.stop(0);
        }
    }

    private static GavioRequest requestFrom(Map<?, ?> testCase) {
        GavioRequest.Builder builder = GavioRequest.builder()
                .provider(Provider.DISCOVERY_ENGINE)
                .model("discovery_engine");
        for (Object rawMessage : list(testCase.get("messages"))) {
            Map<?, ?> message = map(rawMessage);
            builder.message(
                    String.valueOf(message.get("role")),
                    String.valueOf(message.get("content")));
        }
        return builder.build();
    }

    private static Map<String, Object> loadVectors() throws IOException {
        Path current = Path.of("").toAbsolutePath();
        while (current != null) {
            Path candidate = current.resolve(
                    "test-vectors/provider-adapters/discovery-engine.json");
            if (Files.isRegularFile(candidate)) {
                return Json.parseObject(Files.readString(candidate));
            }
            current = current.getParent();
        }
        throw new IllegalStateException("Could not locate Discovery Engine shared vectors");
    }

    private static List<?> list(Object value) {
        return value instanceof List<?> values ? values : List.of();
    }

    private static Map<?, ?> map(Object value) {
        return value instanceof Map<?, ?> values ? values : Map.of();
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> stringMap(Object value) {
        return (Map<String, Object>) value;
    }
}
