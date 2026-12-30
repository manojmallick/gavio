package io.gavio.providers.openrouter;

import io.gavio.CancellationToken;
import io.gavio.GavioException.ProviderCancelledException;
import io.gavio.providers.CancellationSupport;
import io.gavio.providers.ProviderRateLimitFeedback;

import io.gavio.GavioException.ProviderUnavailableException;
import io.gavio.GavioException.RateLimitException;
import io.gavio.GavioException.ServerException;
import io.gavio.json.Json;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.CompletableFuture;

/**
 * Tiny async JSON-over-HTTP helper on {@link HttpClient}.
 *
 * <p>Maps HTTP status families onto Gavio's transient error types so the
 * retry/fallback policies can react: 429 -> RateLimit, 5xx -> Server, else
 * Unavailable.
 */
final class HttpJson {

    private static final HttpClient CLIENT = HttpClient.newHttpClient();

    private HttpJson() {
    }

    static CompletableFuture<Map<String, Object>> postJson(
            String url, Map<String, Object> payload, Map<String, String> headers, double timeoutSeconds) {
        return postJson(url, payload, headers, timeoutSeconds, null);
    }

    static CompletableFuture<Map<String, Object>> postJson(
            String url, Map<String, Object> payload, Map<String, String> headers, double timeoutSeconds,
            CancellationToken cancellationToken) {
        if (cancellationToken != null && cancellationToken.isCancelled()) {
            return CompletableFuture.failedFuture(new ProviderCancelledException(false));
        }

        HttpRequest.Builder builder = HttpRequest.newBuilder()
                .uri(URI.create(url))
                .timeout(Duration.ofMillis((long) (timeoutSeconds * 1000)))
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(Json.write(payload)));
        headers.forEach(builder::header);

        CompletableFuture<Map<String, Object>> request =
                CLIENT.sendAsync(builder.build(), HttpResponse.BodyHandlers.ofString())
                .handle((response, error) -> {
                    if (error != null) {
                        Throwable cause = error.getCause() != null ? error.getCause() : error;
                        throw new ProviderUnavailableException("network error: " + cause.getMessage(), cause);
                    }
                    int code = response.statusCode();
                    String body = response.body();
                    String requestId = requestId(response);
                    if (code == 429) {
                        throw new RateLimitException("429 from provider: " + truncate(body), code, requestId,
                                ProviderRateLimitFeedback.retryAfterMillis(response.headers()));
                    }
                    if (code >= 500) {
                        throw new ServerException(code + " from provider: " + truncate(body), code, requestId);
                    }
                    if (code >= 400) {
                        throw new ProviderUnavailableException(code + " from provider: " + truncate(body), code, requestId);
                    }
                    Map<String, Object> parsed = new LinkedHashMap<>(Json.parseObject(body));
                    if (requestId != null) parsed.put("__gavioProviderRequestId", requestId);
                    parsed.put("__gavioProviderStatusCode", code);
                    return parsed;
                });
        return CancellationSupport.bestEffortCancel(request, cancellationToken);
    }

    private static String requestId(HttpResponse<?> response) {
        for (String name : new String[] {
                "x-request-id", "request-id", "anthropic-request-id", "x-goog-request-id", "x-ms-request-id"}) {
            String value = response.headers().firstValue(name).orElse(null);
            if (value != null && !value.isBlank()) {
                String trimmed = value.trim();
                return trimmed.substring(0, Math.min(512, trimmed.length()));
            }
        }
        return null;
    }

    private static String truncate(String s) {
        if (s == null) {
            return "";
        }
        return s.length() > 200 ? s.substring(0, 200) : s;
    }
}
