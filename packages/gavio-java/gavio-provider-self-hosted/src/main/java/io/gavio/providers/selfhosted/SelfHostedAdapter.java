package io.gavio.providers.selfhosted;

import io.gavio.CancellationToken;
import io.gavio.GavioException;
import io.gavio.GavioException.ConfigurationException;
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
import io.gavio.providers.ChatCompletionsWire;
import io.gavio.providers.ProviderRateLimitFeedback;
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
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.Flow;
import java.util.concurrent.SubmissionPublisher;

/** Shared dependency-free OpenAI Chat Completions contract for self-hosted runtimes. */
public abstract class SelfHostedAdapter extends AbstractProviderAdapter {

    // Self-hosted HTTP servers commonly expose plain HTTP/1.1 only. The JDK
    // default advertises an h2c upgrade on cleartext connections, which vLLM's
    // ASGI server can interpret as an empty request body. Pin this adapter to
    // HTTP/1.1 so the JSON body reaches both vLLM and TGI consistently.
    private static final HttpClient CLIENT = HttpClient.newBuilder()
            .version(HttpClient.Version.HTTP_1_1)
            .build();
    private final String engine;
    private final String apiKey;
    private final String baseUrl;
    private final double timeoutSeconds;
    private final List<EndpointRegion> endpointRegions;

    SelfHostedAdapter(
            String engine,
            String defaultBaseUrl,
            String apiKey,
            String baseUrl,
            double timeoutSeconds,
            List<EndpointRegion> endpointRegions,
            PricingProvider pricing) {
        super(pricing);
        if (!Double.isFinite(timeoutSeconds) || timeoutSeconds <= 0) {
            throw new ConfigurationException("timeoutSeconds must be a positive finite number");
        }
        this.engine = engine;
        String envPrefix = engine.toUpperCase(java.util.Locale.ROOT);
        String configuredUrl = baseUrl != null ? baseUrl : System.getenv(envPrefix + "_BASE_URL");
        if (configuredUrl == null) configuredUrl = defaultBaseUrl;
        this.baseUrl = normalizeBaseUrl(configuredUrl, engine);
        this.apiKey = apiKey != null ? apiKey : System.getenv(envPrefix + "_API_KEY");
        this.timeoutSeconds = timeoutSeconds;
        this.endpointRegions = endpointRegions == null ? List.of() : List.copyOf(endpointRegions);
    }

    @Override
    public final String providerName() {
        return engine;
    }

    @Override
    public final List<EndpointRegion> endpointRegions() {
        return endpointRegions;
    }

    /** Build the OpenAI Chat Completions request body. Pure and shared by both engines. */
    public static Map<String, Object> toProviderPayload(GavioRequest request) {
        return ChatCompletionsWire.toProviderPayload(request, true);
    }

    /** Parse the OpenAI Chat Completions response into normalized parts. Pure and shared. */
    public static ProviderCompletion fromProviderResponse(Map<String, Object> payload) {
        return ChatCompletionsWire.fromProviderResponse(payload);
    }

    private String chatUrl() {
        return baseUrl + "/v1/chat/completions";
    }

    private String healthUrl() {
        return baseUrl + "/health";
    }

    private Map<String, String> headers() {
        return apiKey == null || apiKey.isBlank()
                ? Map.of()
                : Map.of("Authorization", "Bearer " + apiKey);
    }

    @Override
    public CompletableFuture<GavioResponse> complete(GavioRequest request) {
        long started = System.nanoTime();
        HttpRequest.Builder builder = HttpRequest.newBuilder()
                .uri(URI.create(chatUrl()))
                .timeout(Duration.ofMillis((long) (timeoutSeconds * 1000)))
                .header("Content-Type", "application/json");
        headers().forEach(builder::header);
        HttpRequest httpRequest = builder.POST(HttpRequest.BodyPublishers.ofString(Json.write(toProviderPayload(request))))
                .build();
        CompletableFuture<HttpResponse<String>> future = CLIENT.sendAsync(
                httpRequest, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
        return CancellationSupport.bestEffortCancel(future, request.cancellationToken())
                .handle((response, error) -> {
                    if (error == null) return response;
                    Throwable cause = unwrap(error);
                    if (cause instanceof GavioException) throw new CompletionException(cause);
                    throw new CompletionException(new ProviderUnavailableException(
                            engine + " request failed: " + cause.getMessage(), cause));
                })
                .thenApply(response -> {
                    checkStatus(response.statusCode(), response.body(), requestId(response),
                            ProviderRateLimitFeedback.retryAfterMillis(response.headers()));
                    Map<String, Object> data = new LinkedHashMap<>(Json.parseObject(response.body()));
                    String requestId = requestId(response);
                    if (requestId != null) data.put("__gavioProviderRequestId", requestId);
                    data.put("__gavioProviderStatusCode", response.statusCode());
                    return buildCompletionResponse(request, fromProviderResponse(data), started,
                            ChatCompletionsWire.usageBreakdownFromResponse(data));
                });
    }

    @Override
    public CompletableFuture<Boolean> healthCheck() {
        HttpRequest.Builder builder = HttpRequest.newBuilder()
                .uri(URI.create(healthUrl()))
                .timeout(Duration.ofMillis((long) (timeoutSeconds * 1000)))
                .GET();
        headers().forEach(builder::header);
        return CLIENT.sendAsync(builder.build(), HttpResponse.BodyHandlers.discarding())
                .thenApply(response -> response.statusCode() >= 200 && response.statusCode() < 300)
                .exceptionally(error -> false);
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
            HttpRequest.Builder builder = HttpRequest.newBuilder()
                    .uri(URI.create(chatUrl()))
                    .timeout(Duration.ofMillis((long) (timeoutSeconds * 1000)))
                    .header("Content-Type", "application/json")
                    .header("Accept", "text/event-stream");
            headers().forEach(builder::header);
            HttpRequest httpRequest = builder.POST(HttpRequest.BodyPublishers.ofString(Json.write(payload))).build();
            CompletableFuture<HttpResponse<InputStream>> future = CLIENT.sendAsync(
                    httpRequest, HttpResponse.BodyHandlers.ofInputStream());
            CancellationSupport.bestEffortCancel(future, request.cancellationToken())
                    .whenComplete((response, error) -> {
                        if (error != null) {
                            chunks.closeExceptionally(asProviderError(unwrap(error)));
                        } else {
                            CompletableFuture.runAsync(() -> consumeStream(request, response, chunks));
                        }
                    });
        };
    }

    private void consumeStream(
            GavioRequest request,
            HttpResponse<InputStream> response,
            SubmissionPublisher<String> chunks) {
        int status = response.statusCode();
        String requestId = requestId(response);
        try (InputStream input = response.body()) {
            if (status >= 400) {
                String detail = new String(input.readNBytes(200), StandardCharsets.UTF_8);
                checkStatus(status, detail, requestId, ProviderRateLimitFeedback.retryAfterMillis(response.headers()));
            }
            CancellationToken token = request.cancellationToken();
            AutoCloseable cancellation = token == null ? () -> { } : token.onCancel(() -> {
                try { input.close(); } catch (IOException ignored) { }
            });
            try (BufferedReader reader = new BufferedReader(new InputStreamReader(input, StandardCharsets.UTF_8))) {
                List<String> dataLines = new ArrayList<>();
                String line;
                while ((line = reader.readLine()) != null) {
                    if (token != null && token.isCancelled()) throw new ProviderCancelledException(true);
                    if (line.isEmpty()) {
                        if (dispatch(dataLines, chunks)) break;
                        dataLines.clear();
                    } else if (line.startsWith("data:")) {
                        dataLines.add(line.substring(5).stripLeading());
                    }
                }
            } finally {
                try { cancellation.close(); } catch (Exception ignored) { }
            }
            chunks.close();
        } catch (Throwable error) {
            CancellationToken token = request.cancellationToken();
            if (token != null && token.isCancelled()) {
                chunks.closeExceptionally(new ProviderCancelledException(true));
            } else {
                chunks.closeExceptionally(asProviderError(error));
            }
        }
    }

    private boolean dispatch(List<String> dataLines, SubmissionPublisher<String> chunks) {
        if (dataLines.isEmpty()) return false;
        String data = String.join("\n", dataLines);
        if ("[DONE]".equals(data)) return true;
        Map<String, Object> event;
        try {
            event = Json.parseObject(data);
        } catch (RuntimeException error) {
            throw new ProviderUnavailableException(engine + " sent malformed streaming JSON", error);
        }
        if (event.get("error") instanceof Map<?, ?> error) {
            Object message = error.get("message");
            throw new ProviderException(engine + " stream error: "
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

    private void checkStatus(int status, String body, String requestId, Long retryAfterMs) {
        if (status < 400) return;
        String detail = body == null ? "" : body.substring(0, Math.min(200, body.length()));
        if (apiKey != null && !apiKey.isBlank()) detail = detail.replace(apiKey, "[redacted]");
        if (status == 429) throw new RateLimitException(status + " from " + engine + ": " + detail,
                status, requestId, retryAfterMs);
        if (status >= 500) throw new ServerException(status + " from " + engine + ": " + detail, status, requestId);
        throw new ProviderUnavailableException(status + " from " + engine + ": " + detail, status, requestId);
    }

    private static Throwable asProviderError(Throwable error) {
        if (error instanceof GavioException) return error;
        return new ProviderUnavailableException("self-hosted stream failed: " + error.getMessage(), error);
    }

    private static String requestId(HttpResponse<?> response) {
        for (String name : new String[] {"x-request-id", "request-id"}) {
            String value = response.headers().firstValue(name).orElse(null);
            if (value != null && !value.isBlank()) {
                String normalized = value.trim();
                return normalized.substring(0, Math.min(512, normalized.length()));
            }
        }
        return null;
    }

    private static Throwable unwrap(Throwable error) {
        return error instanceof CompletionException && error.getCause() != null ? error.getCause() : error;
    }

    private static String normalizeBaseUrl(String value, String engine) {
        if (value == null || value.isBlank()) throw new ConfigurationException(engine + " baseUrl must not be empty");
        URI uri;
        try {
            uri = URI.create(value.trim());
        } catch (IllegalArgumentException error) {
            throw new ConfigurationException(engine + " baseUrl must be a valid http(s) URL");
        }
        if (!("http".equalsIgnoreCase(uri.getScheme()) || "https".equalsIgnoreCase(uri.getScheme()))
                || uri.getHost() == null || uri.getRawUserInfo() != null
                || uri.getRawQuery() != null || uri.getRawFragment() != null) {
            throw new ConfigurationException(
                    engine + " baseUrl must be an http(s) URL without user info, query, or fragment");
        }
        String normalized = value.trim().replaceAll("/+$", "");
        if (normalized.endsWith("/v1")) normalized = normalized.substring(0, normalized.length() - 3);
        return normalized;
    }
}
