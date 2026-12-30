package io.gavio.providers.mistral;

import io.gavio.CancellationToken;
import io.gavio.GavioException.ConfigurationException;
import io.gavio.GavioException;
import io.gavio.GavioException.ProviderCancelledException;
import io.gavio.GavioException.ProviderException;
import io.gavio.GavioException.ProviderUnavailableException;
import io.gavio.GavioException.RateLimitException;
import io.gavio.GavioException.ServerException;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.PricingProvider;
import io.gavio.json.Json;
import io.gavio.providers.AbstractProviderAdapter;
import io.gavio.providers.CancellationSupport;
import io.gavio.providers.ProviderRateLimitFeedback;
import io.gavio.providers.ChatCompletionsWire;
import io.gavio.toolcalling.ProviderCompletion;
import io.gavio.types.EndpointRegion;
import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.Flow;
import java.util.concurrent.SubmissionPublisher;

/** Mistral La Plateforme native Chat Completions adapter. */
public final class MistralAdapter extends AbstractProviderAdapter {

    private static final HttpClient CLIENT = HttpClient.newHttpClient();
    private static final Map<String, String> BASE_URLS = Map.of(
            "global", "https://api.mistral.ai/v1",
            "eu", "https://api.eu.mistral.ai/v1",
            "us", "https://api.us.mistral.ai/v1");

    private final String apiKey;
    private final String baseUrl;
    private final double timeoutSeconds;
    private final String officialRegion;

    private MistralAdapter(String apiKey, String baseUrl, String region, double timeoutSeconds,
            PricingProvider pricing) {
        super(pricing);
        String selected = region == null || region.isBlank() ? "global" : region.trim().toLowerCase(Locale.ROOT);
        if (!BASE_URLS.containsKey(selected)) {
            throw new ConfigurationException("unsupported Mistral region " + selected);
        }
        if (baseUrl != null && baseUrl.isBlank()) {
            throw new ConfigurationException("Mistral baseUrl must not be empty");
        }
        this.baseUrl = stripTrailingSlash(baseUrl == null ? BASE_URLS.get(selected) : baseUrl.trim());
        this.officialRegion = baseUrl == null ? selected : detectOfficialRegion(this.baseUrl);
        if (baseUrl != null && officialRegion != null && region != null
                && !officialRegion.equals(selected)) {
            throw new ConfigurationException("Mistral region does not match the official baseUrl host");
        }
        this.apiKey = apiKey != null ? apiKey : System.getenv("MISTRAL_API_KEY");
        this.timeoutSeconds = timeoutSeconds;
    }

    @Override
    public String providerName() {
        return "mistral";
    }

    @Override
    public List<EndpointRegion> endpointRegions() {
        if ("eu".equals(officialRegion) || "us".equals(officialRegion)) {
            return List.of(new EndpointRegion("mistral:" + officialRegion, officialRegion));
        }
        return List.of();
    }

    private Map<String, String> headers() {
        if (apiKey == null || apiKey.isBlank()) {
            throw new ConfigurationException("MISTRAL_API_KEY not set (pass apiKey or set the env var)");
        }
        return Map.of("Authorization", "Bearer " + apiKey);
    }

    /** Build the native Mistral Chat Completions request body. Pure: no network. */
    public static Map<String, Object> toProviderPayload(GavioRequest request) {
        return ChatCompletionsWire.toProviderPayload(request, true);
    }

    /** Parse a native Mistral Chat Completions response. Pure: no network. */
    public static ProviderCompletion fromProviderResponse(Map<String, Object> payload) {
        return ChatCompletionsWire.fromProviderResponse(payload);
    }

    @Override
    public CompletableFuture<GavioResponse> complete(GavioRequest request) {
        long started = System.nanoTime();
        HttpRequest httpRequest = HttpRequest.newBuilder()
                .uri(URI.create(baseUrl + "/chat/completions"))
                .timeout(Duration.ofMillis((long) (timeoutSeconds * 1000)))
                .header("Content-Type", "application/json")
                .headers(headers().entrySet().stream().flatMap(e -> java.util.stream.Stream.of(e.getKey(), e.getValue()))
                        .toArray(String[]::new))
                .POST(HttpRequest.BodyPublishers.ofString(Json.write(toProviderPayload(request))))
                .build();
        CompletableFuture<HttpResponse<String>> future = CLIENT.sendAsync(
                httpRequest, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
        return CancellationSupport.bestEffortCancel(future, request.cancellationToken())
                .handle((response, error) -> {
                    if (error == null) return response;
                    Throwable cause = unwrap(error);
                    if (cause instanceof GavioException) {
                        throw new CompletionException(cause);
                    }
                    throw new CompletionException(new ProviderUnavailableException(
                            "network error: " + cause.getMessage(), cause));
                })
                .thenApply(response -> {
                    int status = response.statusCode();
                    String requestId = requestId(response);
                    String body = response.body();
                    if (status == 429) throw new RateLimitException("429 from Mistral: " + truncate(body), status,
                            requestId, ProviderRateLimitFeedback.retryAfterMillis(response.headers()));
                    if (status >= 500) throw new ServerException(status + " from Mistral: " + truncate(body), status, requestId);
                    if (status >= 400) throw new ProviderUnavailableException(status + " from Mistral: " + truncate(body), status, requestId);
                    Map<String, Object> data = new LinkedHashMap<>(Json.parseObject(body));
                    if (requestId != null) data.put("__gavioProviderRequestId", requestId);
                    data.put("__gavioProviderStatusCode", status);
                    return buildCompletionResponse(request, fromProviderResponse(data), started,
                            ChatCompletionsWire.usageBreakdownFromResponse(data));
                });
    }

    @Override
    public Flow.Publisher<String> stream(GavioRequest request) {
        if (!request.tools().isEmpty()) {
            throw new ConfigurationException(
                    "stream() does not support tools (streaming tool-call deltas are not supported); use complete()");
        }
        return subscriber -> {
            SubmissionPublisher<String> chunks = new SubmissionPublisher<>();
            chunks.subscribe(subscriber);
            Map<String, Object> payload = new LinkedHashMap<>(toProviderPayload(request));
            payload.put("stream", true);
            HttpRequest httpRequest;
            try {
                httpRequest = HttpRequest.newBuilder()
                        .uri(URI.create(baseUrl + "/chat/completions"))
                        .timeout(Duration.ofMillis((long) (timeoutSeconds * 1000)))
                        .header("Content-Type", "application/json")
                        .header("Accept", "text/event-stream")
                        .headers(headers().entrySet().stream().flatMap(e -> java.util.stream.Stream.of(e.getKey(), e.getValue()))
                                .toArray(String[]::new))
                        .POST(HttpRequest.BodyPublishers.ofString(Json.write(payload)))
                        .build();
            } catch (Throwable error) {
                chunks.closeExceptionally(error);
                return;
            }
            CompletableFuture<HttpResponse<InputStream>> future = CLIENT.sendAsync(
                    httpRequest, HttpResponse.BodyHandlers.ofInputStream());
            CancellationSupport.bestEffortCancel(future, request.cancellationToken())
                    .whenComplete((response, error) -> {
                        if (error != null) {
                            chunks.closeExceptionally(asProviderError(unwrap(error)));
                            return;
                        }
                        CompletableFuture.runAsync(() -> consumeStream(request, response, chunks));
                    });
        };
    }

    private void consumeStream(
            GavioRequest request, HttpResponse<InputStream> response, SubmissionPublisher<String> chunks) {
        int status = response.statusCode();
        String requestId = requestId(response);
        try (InputStream body = response.body()) {
            if (status >= 400) {
                String detail = new String(body.readNBytes(200), StandardCharsets.UTF_8);
                if (status == 429) throw new RateLimitException("429 from Mistral: " + detail, status,
                        requestId, ProviderRateLimitFeedback.retryAfterMillis(response.headers()));
                if (status >= 500) throw new ServerException(status + " from Mistral: " + detail, status, requestId);
                throw new ProviderUnavailableException(status + " from Mistral: " + detail, status, requestId);
            }
            CancellationToken token = request.cancellationToken();
            AutoCloseable cancellation = token == null ? () -> { } : token.onCancel(() -> {
                try { body.close(); } catch (IOException ignored) { }
            });
            try (BufferedReader reader = new BufferedReader(new InputStreamReader(body, StandardCharsets.UTF_8))) {
                List<String> dataLines = new ArrayList<>();
                String line;
                while ((line = reader.readLine()) != null) {
                    if (token != null && token.isCancelled()) throw new ProviderCancelledException(true);
                    if (line.isEmpty()) {
                        if (dispatch(dataLines, chunks)) {
                            dataLines.clear();
                            break;
                        }
                        dataLines.clear();
                    } else if (line.startsWith("data:")) {
                        dataLines.add(line.substring(5).stripLeading());
                    }
                }
                if (!dataLines.isEmpty()) dispatch(dataLines, chunks);
            } finally {
                try { cancellation.close(); } catch (Exception ignored) { }
            }
            chunks.close();
        } catch (Throwable error) {
            CancellationToken token = request.cancellationToken();
            if (token != null && token.isCancelled()) {
                chunks.closeExceptionally(new ProviderCancelledException(true));
                return;
            }
            chunks.closeExceptionally(asProviderError(error));
        }
    }

    private static Throwable asProviderError(Throwable error) {
        if (error instanceof GavioException) return error;
        return new ProviderUnavailableException("network error: " + error.getMessage(), error);
    }

    @SuppressWarnings("unchecked")
    private static boolean dispatch(List<String> dataLines, SubmissionPublisher<String> chunks) {
        if (dataLines.isEmpty()) return false;
        String data = String.join("\n", dataLines);
        if ("[DONE]".equals(data)) return true;
        Map<String, Object> event;
        try {
            event = Json.parseObject(data);
        } catch (RuntimeException error) {
            throw new ProviderUnavailableException("Mistral sent malformed streaming JSON", error);
        }
        if (event.get("error") instanceof Map<?, ?> error) {
            Object message = error.get("message");
            throw new ProviderException("Mistral stream error: "
                    + (message instanceof String text ? text : "provider error"));
        }
        if (event.get("choices") instanceof List<?> choices && !choices.isEmpty()
                && choices.get(0) instanceof Map<?, ?> choice
                && choice.get("delta") instanceof Map<?, ?> delta
                && delta.get("content") instanceof String content && !content.isEmpty()) {
            chunks.submit(content);
        }
        return false;
    }

    @Override
    public CompletableFuture<Boolean> healthCheck() {
        return CompletableFuture.completedFuture(apiKey != null && !apiKey.isBlank());
    }

    private static String detectOfficialRegion(String value) {
        try {
            URI uri = URI.create(value);
            if (!"https".equalsIgnoreCase(uri.getScheme()) || uri.getRawUserInfo() != null
                    || uri.getPort() != -1 || uri.getRawQuery() != null || uri.getRawFragment() != null
                    || !"/v1".equals(uri.getPath().replaceAll("/+$", ""))) return null;
            return switch (uri.getHost().toLowerCase(Locale.ROOT)) {
                case "api.mistral.ai" -> "global";
                case "api.eu.mistral.ai" -> "eu";
                case "api.us.mistral.ai" -> "us";
                default -> null;
            };
        } catch (RuntimeException error) {
            return null;
        }
    }

    private static String requestId(HttpResponse<?> response) {
        for (String name : new String[] {"x-request-id", "request-id"}) {
            String value = response.headers().firstValue(name).orElse(null);
            if (value != null && !value.isBlank()) return value.trim().substring(0, Math.min(512, value.trim().length()));
        }
        return null;
    }

    private static String truncate(String value) {
        return value == null ? "" : value.substring(0, Math.min(200, value.length()));
    }

    private static Throwable unwrap(Throwable error) {
        return error instanceof CompletionException && error.getCause() != null ? error.getCause() : error;
    }

    private static String stripTrailingSlash(String value) {
        return value.replaceAll("/+$", "");
    }

    public static Builder builder() {
        return new Builder();
    }

    /** Fluent construction without a third-party HTTP dependency. */
    public static final class Builder {
        private String apiKey;
        private String baseUrl;
        private String region;
        private double timeoutSeconds = 30.0;
        private PricingProvider pricing;

        public Builder apiKey(String value) { apiKey = value; return this; }
        public Builder baseUrl(String value) { baseUrl = value; return this; }
        public Builder region(String value) { region = value; return this; }
        public Builder timeoutSeconds(double value) { timeoutSeconds = value; return this; }
        public Builder pricing(PricingProvider value) { pricing = value; return this; }

        public MistralAdapter build() {
            return new MistralAdapter(apiKey, baseUrl, region, timeoutSeconds, pricing);
        }
    }
}
