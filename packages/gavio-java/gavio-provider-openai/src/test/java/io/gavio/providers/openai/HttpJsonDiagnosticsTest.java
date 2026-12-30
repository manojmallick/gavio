package io.gavio.providers.openai;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import com.sun.net.httpserver.HttpServer;
import io.gavio.GavioException.RateLimitException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.Map;
import java.util.concurrent.CompletionException;
import org.junit.jupiter.api.Test;

class HttpJsonDiagnosticsTest {

    @Test
    void successPreservesProviderRequestIdThroughCompletionParsing() throws Exception {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/ok", exchange -> {
            byte[] body = "{\"choices\":[{\"message\":{\"content\":\"ok\"},\"finish_reason\":\"stop\"}],\"model\":\"gpt-test\"}"
                    .getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().add("x-request-id", "provider-123");
            exchange.sendResponseHeaders(200, body.length);
            try (var output = exchange.getResponseBody()) {
                output.write(body);
            }
        });
        server.start();
        try {
            String url = "http://127.0.0.1:" + server.getAddress().getPort() + "/ok";
            Map<String, Object> data = HttpJson.postJson(url, Map.of(), Map.of(), 3).join();
            assertEquals("provider-123", data.get("__gavioProviderRequestId"));
            assertEquals("provider-123", OpenAiAdapter.fromProviderResponse(data).providerRequestId());
            assertEquals(200, OpenAiAdapter.fromProviderResponse(data).providerStatusCode());
        } finally {
            server.stop(0);
        }
    }

    @Test
    void rateLimitErrorPreservesProviderRequestId() throws Exception {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/limited", exchange -> {
            byte[] body = "slow down".getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().add("request-id", "provider-429");
            exchange.getResponseHeaders().add("Retry-After", "1.25");
            exchange.sendResponseHeaders(429, body.length);
            try (var output = exchange.getResponseBody()) {
                output.write(body);
            }
        });
        server.start();
        try {
            String url = "http://127.0.0.1:" + server.getAddress().getPort() + "/limited";
            CompletionException failure = assertThrows(
                    CompletionException.class, () -> HttpJson.postJson(url, Map.of(), Map.of(), 3).join());
            RateLimitException rateLimit = (RateLimitException) failure.getCause();
            assertEquals(429, rateLimit.statusCode());
            assertEquals("provider-429", rateLimit.providerRequestId());
            assertEquals(1_250L, rateLimit.retryAfterMs());
        } finally {
            server.stop(0);
        }
    }
}
