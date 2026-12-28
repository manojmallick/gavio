package io.gavio.vectors;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.sun.net.httpserver.HttpServer;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.Gateway;
import io.gavio.GavioException;
import io.gavio.CancellationToken;
import io.gavio.json.Json;
import io.gavio.PricingProvider;
import io.gavio.providers.ProviderAdapter;
import io.gavio.providers.RegionAwareAdapter;
import io.gavio.providers.anthropic.AnthropicAdapter;
import io.gavio.providers.azure.AzureOpenAiAdapter;
import io.gavio.providers.gemini.GeminiAdapter;
import io.gavio.providers.ollama.OllamaAdapter;
import io.gavio.providers.openai.OpenAiAdapter;
import io.gavio.providers.openrouter.OpenRouterAdapter;
import io.gavio.types.Provider;
import io.gavio.types.EndpointRegion;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.CompletionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.stream.Stream;
import org.junit.jupiter.api.DynamicTest;
import org.junit.jupiter.api.TestFactory;

/** Shared offline success and absent-usage cases for current provider paths. */
class ProviderConformanceB2Test {

    private static Path vectorFile() {
        Path dir = Path.of("").toAbsolutePath();
        while (dir != null) {
            Path candidate = dir.resolve("test-vectors/provider-adapters/v4.1-b2.json");
            if (Files.isRegularFile(candidate)) return candidate;
            dir = dir.getParent();
        }
        throw new IllegalStateException("could not locate test-vectors/provider-adapters/v4.1-b2.json");
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> successCases() throws IOException {
        Map<String, Object> vectors = Json.parseObject(Files.readString(vectorFile()));
        return (List<Map<String, Object>>) vectors.get("successCases");
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> map(Object value) {
        return (Map<String, Object>) value;
    }

    private static String string(Map<String, Object> value, String key) {
        return (String) value.get(key);
    }

    private static int number(Map<String, Object> value, String key) {
        return ((Number) value.get(key)).intValue();
    }

    private static ProviderAdapter adapter(String provider, String base) {
        return adapter(provider, base, 30.0);
    }

    private static ProviderAdapter adapter(String provider, String base, double timeoutSeconds) {
        return adapter(provider, base, timeoutSeconds, null);
    }

    private static ProviderAdapter adapter(
            String provider, String base, double timeoutSeconds, PricingProvider pricing) {
        return switch (provider) {
            case "openai" -> OpenAiAdapter.builder().apiKey("offline").baseUrl(base)
                    .timeoutSeconds(timeoutSeconds).pricing(pricing).build();
            case "anthropic" -> AnthropicAdapter.builder().apiKey("offline").baseUrl(base + "/v1")
                    .timeoutSeconds(timeoutSeconds).pricing(pricing).build();
            case "gemini" -> GeminiAdapter.builder().apiKey("offline").baseUrl(base)
                    .timeoutSeconds(timeoutSeconds).pricing(pricing).build();
            case "azure_openai" -> AzureOpenAiAdapter.builder().apiKey("offline")
                    .endpoint(base).deployment("b2-deployment").apiVersion("2026-01-01")
                    .timeoutSeconds(timeoutSeconds).pricing(pricing).build();
            case "openrouter" -> OpenRouterAdapter.builder().apiKey("offline").baseUrl(base + "/api/v1")
                    .timeoutSeconds(timeoutSeconds).pricing(pricing).build();
            case "ollama" -> OllamaAdapter.builder().baseUrl(base).timeoutSeconds(timeoutSeconds)
                    .pricing(pricing).build();
            default -> throw new IllegalArgumentException("unknown B2 provider " + provider);
        };
    }

    private static GavioRequest request(Map<String, Object> providerCase) {
        return request(providerCase, null);
    }

    private static GavioRequest request(
            Map<String, Object> providerCase, CancellationToken cancellationToken) {
        return GavioRequest.builder()
                .provider(Provider.coerce(providerCase.get("provider")))
                .model(string(providerCase, "model"))
                .message("user", "B2 fixture prompt")
                .cancellationToken(cancellationToken)
                .build();
    }

    private static Map<String, Object> responseWithoutUsage(Map<String, Object> providerCase) {
        Map<String, Object> response = new LinkedHashMap<>(map(providerCase.get("response")));
        String provider = string(providerCase, "provider");
        if ("openai".equals(provider) || "azure_openai".equals(provider)
                || "openrouter".equals(provider) || "anthropic".equals(provider)) {
            response.remove("usage");
        } else if ("gemini".equals(provider)) {
            response.remove("usageMetadata");
        } else {
            response.remove("prompt_eval_count");
            response.remove("eval_count");
        }
        return response;
    }

    private static final class FixtureServer implements AutoCloseable {
        private final HttpServer server;
        private final AtomicInteger dispatches = new AtomicInteger();
        private final CountDownLatch dispatched = new CountDownLatch(1);
        private final CountDownLatch responseFinished = new CountDownLatch(1);

        FixtureServer(Map<String, Object> response) throws IOException {
            this(200, Json.write(response), 0);
        }

        FixtureServer(int status, String responseBody, long delayMillis) throws IOException {
            server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
            byte[] body = responseBody.getBytes(StandardCharsets.UTF_8);
            server.createContext("/", exchange -> {
                try {
                    dispatches.incrementAndGet();
                    dispatched.countDown();
                    exchange.getRequestBody().readAllBytes();
                    if (delayMillis > 0) {
                        try {
                            Thread.sleep(delayMillis);
                        } catch (InterruptedException interrupted) {
                            Thread.currentThread().interrupt();
                            return;
                        }
                    }
                    exchange.getResponseHeaders().add("Content-Type", "application/json");
                    exchange.getResponseHeaders().add("x-request-id", "b2-scripted-request");
                    try {
                        exchange.sendResponseHeaders(status, body.length);
                        exchange.getResponseBody().write(body);
                    } catch (IOException ignored) {
                        // The client may have timed out before the scripted response was sent.
                    }
                } finally {
                    responseFinished.countDown();
                    exchange.close();
                }
            });
            server.start();
        }

        String baseUrl() {
            return "http://127.0.0.1:" + server.getAddress().getPort();
        }

        int dispatches() {
            return dispatches.get();
        }

        boolean awaitDispatch() throws InterruptedException {
            return dispatched.await(2, TimeUnit.SECONDS);
        }

        boolean awaitResponseFinished() throws InterruptedException {
            return responseFinished.await(2, TimeUnit.SECONDS);
        }

        @Override
        public void close() {
            server.stop(0);
        }
    }

    @TestFactory
    Stream<DynamicTest> completeSuccessUsesLocalScriptedResponses() throws IOException {
        List<DynamicTest> tests = new ArrayList<>();
        for (Map<String, Object> providerCase : successCases()) {
            String name = string(providerCase, "provider");
            tests.add(DynamicTest.dynamicTest(name + " complete.success", () -> {
                try (FixtureServer fixture = new FixtureServer(map(providerCase.get("response")))) {
                    GavioResponse actual = adapter(name, fixture.baseUrl()).complete(request(providerCase)).join();
                    Map<String, Object> expected = map(providerCase.get("expected"));
                    assertEquals(string(expected, "content"), actual.content());
                    assertEquals(number(expected, "promptTokens"), actual.usage().promptTokens());
                    assertEquals(number(expected, "completionTokens"), actual.usage().completionTokens());
                    assertEquals(string(expected, "modelVersion"), actual.modelVersion());
                    assertEquals("provider-reported", actual.metadata().get("usageBasis"));
                    assertNotNull(actual.metadata().get("gavioCostAssessment"));
                }
            }));
        }
        return tests.stream();
    }

    @TestFactory
    Stream<DynamicTest> missingUsageIsPreservedAsUnknown() throws IOException {
        List<DynamicTest> tests = new ArrayList<>();
        for (Map<String, Object> providerCase : successCases()) {
            String name = string(providerCase, "provider");
            tests.add(DynamicTest.dynamicTest(name + " usage.absent", () -> {
                try (FixtureServer fixture = new FixtureServer(responseWithoutUsage(providerCase))) {
                    GavioResponse actual = adapter(name, fixture.baseUrl()).complete(request(providerCase)).join();
                    assertEquals("unknown", actual.metadata().get("usageBasis"));
                    Map<String, Object> assessment = map(actual.metadata().get("gavioCostAssessment"));
                    assertEquals("unknown", assessment.get("status"));
                    assertEquals(null, assessment.get("amount"));
                    assertEquals(null, assessment.get("amountUsd"));
                    assertEquals("provider-usage-unavailable", assessment.get("reason"));
                    assertNotNull(actual.content());
                }
            }));
        }
        return tests.stream();
    }

    @TestFactory
    Stream<DynamicTest> pricingMetadataDistinguishesConfiguredAndUnknownRates() throws IOException {
        List<DynamicTest> tests = new ArrayList<>();
        for (Map<String, Object> providerCase : successCases()) {
            String name = string(providerCase, "provider");
            String expectedModelVersion = string(map(providerCase.get("expected")), "modelVersion");
            tests.add(DynamicTest.dynamicTest(name + " pricing.metadata", () -> {
                PricingProvider pricing = new PricingProvider(
                        Map.of(expectedModelVersion, new double[] {0.001, 0.002}));
                try (FixtureServer fixture = new FixtureServer(map(providerCase.get("response")))) {
                    GavioResponse priced = adapter(name, fixture.baseUrl(), 30.0, pricing)
                            .complete(request(providerCase)).join();
                    Map<String, Object> pricedAssessment = map(priced.metadata().get("gavioCostAssessment"));
                    assertEquals("priced", pricedAssessment.get("status"));
                    assertNotNull(pricedAssessment.get("amountUsd"));
                    assertEquals("caller-override", pricedAssessment.get("resolutionSource"));
                }

                Map<String, Object> unpricedResponse = new LinkedHashMap<>(map(providerCase.get("response")));
                if ("gemini".equals(name)) unpricedResponse.put("modelVersion", "b2-unpriced-model");
                else unpricedResponse.put("model", "b2-unpriced-model");
                try (FixtureServer fixture = new FixtureServer(unpricedResponse)) {
                    GavioResponse unpriced = adapter(name, fixture.baseUrl()).complete(request(providerCase)).join();
                    Map<String, Object> unpricedAssessment = map(unpriced.metadata().get("gavioCostAssessment"));
                    assertEquals("unknown", unpricedAssessment.get("status"));
                    assertEquals(null, unpricedAssessment.get("amountUsd"));
                }
            }));
        }
        return tests.stream();
    }

    @TestFactory
    Stream<DynamicTest> streamingIsExplicitlyUnsupported() throws IOException {
        List<DynamicTest> tests = new ArrayList<>();
        for (Map<String, Object> providerCase : successCases()) {
            String name = string(providerCase, "provider");
            for (String scenario : List.of("stream.delta", "stream.terminal-usage")) {
                tests.add(DynamicTest.dynamicTest(name + " " + scenario, () -> {
                    assertThrows(GavioException.ProviderException.class,
                            () -> adapter(name, "http://127.0.0.1:1").stream(request(providerCase)));
                }));
            }
        }
        return tests.stream();
    }

    @TestFactory
    Stream<DynamicTest> embeddingsAreExplicitlyUnsupported() throws IOException {
        List<DynamicTest> tests = new ArrayList<>();
        for (Map<String, Object> providerCase : successCases()) {
            String name = string(providerCase, "provider");
            tests.add(DynamicTest.dynamicTest(name + " capability.unsupported", () -> {
                CompletionException thrown = assertThrows(CompletionException.class,
                        () -> adapter(name, "http://127.0.0.1:1").embed(request(providerCase)).join());
                assertEquals(GavioException.ProviderException.class, thrown.getCause().getClass());
            }));
        }
        return tests.stream();
    }

    @TestFactory
    Stream<DynamicTest> residencyDenialsHappenBeforeProviderDispatch() throws IOException {
        List<DynamicTest> tests = new ArrayList<>();
        for (Map<String, Object> providerCase : successCases()) {
            String name = string(providerCase, "provider");
            tests.add(DynamicTest.dynamicTest(name + " region.missing", () -> {
                Gateway gateway = Gateway.builder().adapter(adapter(name, "http://127.0.0.1:1"))
                        .model(string(providerCase, "model")).build();
                CompletionException thrown = assertThrows(CompletionException.class,
                        () -> gateway.complete(requestWithResidency(providerCase, "eu")).join());
                assertEquals(GavioException.ResidencyPolicyBlockedException.class, thrown.getCause().getClass());
            }));
            tests.add(DynamicTest.dynamicTest(name + " region.disallowed", () -> {
                ProviderAdapter delegate = adapter(name, "http://127.0.0.1:1");
                ProviderAdapter regionDeclared = RegionAwareAdapter.withEndpointRegions(
                        delegate, List.of(new EndpointRegion("us-east-1", "us")));
                Gateway gateway = Gateway.builder().adapter(regionDeclared)
                        .model(string(providerCase, "model")).build();
                CompletionException thrown = assertThrows(CompletionException.class,
                        () -> gateway.complete(requestWithResidency(providerCase, "eu")).join());
                assertEquals(GavioException.ResidencyPolicyBlockedException.class, thrown.getCause().getClass());
            }));
        }
        return tests.stream();
    }

    @TestFactory
    Stream<DynamicTest> errorMappingUsesLocalScriptedHttp() throws IOException {
        List<DynamicTest> tests = new ArrayList<>();
        for (Map<String, Object> providerCase : successCases()) {
            String name = string(providerCase, "provider");
            for (int status : List.of(401, 429, 500)) {
                tests.add(DynamicTest.dynamicTest(name + " error.mapping " + status, () -> {
                    try (FixtureServer fixture = new FixtureServer(status, "{\"error\":\"scripted\"}", 0)) {
                        CompletionException thrown = assertThrows(CompletionException.class,
                                () -> adapter(name, fixture.baseUrl()).complete(request(providerCase)).join());
                        GavioException.ProviderException error = (GavioException.ProviderException) thrown.getCause();
                        assertEquals(status, error.statusCode());
                        assertEquals("b2-scripted-request", error.providerRequestId());
                        if (status == 429) assertEquals(GavioException.RateLimitException.class, error.getClass());
                        if (status == 500) assertEquals(GavioException.ServerException.class, error.getClass());
                        if (status == 401) assertEquals(GavioException.ProviderUnavailableException.class, error.getClass());
                        assertEquals(1, fixture.dispatches());
                    }
                }));
            }
        }
        return tests.stream();
    }

    @TestFactory
    Stream<DynamicTest> timeoutIsEnforcedByLocalScriptedHttp() throws IOException {
        List<DynamicTest> tests = new ArrayList<>();
        for (Map<String, Object> providerCase : successCases()) {
            String name = string(providerCase, "provider");
            tests.add(DynamicTest.dynamicTest(name + " request.timeout", () -> {
                try (FixtureServer fixture = new FixtureServer(200, Json.write(map(providerCase.get("response"))), 1000)) {
                    CompletionException thrown = assertThrows(CompletionException.class,
                            () -> adapter(name, fixture.baseUrl(), 0.3).complete(request(providerCase)).join());
                    assertEquals(GavioException.ProviderUnavailableException.class, thrown.getCause().getClass());
                    assertEquals(1, fixture.dispatches());
                }
            }));
        }
        return tests.stream();
    }

    @TestFactory
    Stream<DynamicTest> cancellationBeforeDispatchDoesNotReachProvider() throws IOException {
        List<DynamicTest> tests = new ArrayList<>();
        for (Map<String, Object> providerCase : successCases()) {
            String name = string(providerCase, "provider");
            tests.add(DynamicTest.dynamicTest(name + " request.cancel before dispatch", () -> {
                CancellationToken token = new CancellationToken();
                token.cancel();
                try (FixtureServer fixture = new FixtureServer(map(providerCase.get("response")))) {
                    CompletionException thrown = assertThrows(CompletionException.class,
                            () -> adapter(name, fixture.baseUrl())
                                    .complete(request(providerCase, token)).join());
                    GavioException.ProviderCancelledException error =
                            (GavioException.ProviderCancelledException) thrown.getCause();
                    assertEquals(false, error.providerDispatched());
                    assertEquals("not-applicable", error.costAssessment().get("status"));
                    assertEquals(0, fixture.dispatches());
                }
            }));
        }
        return tests.stream();
    }

    @TestFactory
    Stream<DynamicTest> cancellationAfterDispatchMarksSpendUnknown() throws IOException {
        List<DynamicTest> tests = new ArrayList<>();
        for (Map<String, Object> providerCase : successCases()) {
            String name = string(providerCase, "provider");
            tests.add(DynamicTest.dynamicTest(name + " request.cancel after dispatch", () -> {
                CancellationToken token = new CancellationToken();
                try (FixtureServer fixture = new FixtureServer(
                        200, Json.write(map(providerCase.get("response"))), 300)) {
                    var call = adapter(name, fixture.baseUrl()).complete(request(providerCase, token));
                    assertTrue(fixture.awaitDispatch());
                    token.cancel();
                    CompletionException thrown = assertThrows(CompletionException.class, call::join);
                    GavioException.ProviderCancelledException error =
                            (GavioException.ProviderCancelledException) thrown.getCause();
                    assertEquals(true, error.providerDispatched());
                    assertEquals("unknown", error.costAssessment().get("status"));
                    assertEquals(null, error.costAssessment().get("amountUsd"));
                    assertEquals("provider-acceptance-unknown", error.costAssessment().get("reason"));
                    assertEquals(1, fixture.dispatches());
                    assertTrue(fixture.awaitResponseFinished());
                }
            }));
        }
        return tests.stream();
    }

    private static GavioRequest requestWithResidency(Map<String, Object> providerCase, String residency) {
        return GavioRequest.builder()
                .provider(Provider.coerce(providerCase.get("provider")))
                .model(string(providerCase, "model"))
                .message("user", "B2 fixture prompt")
                .residency(residency)
                .build();
    }
}
