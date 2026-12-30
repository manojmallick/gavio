package io.gavio.providers;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;

import java.net.http.HttpHeaders;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

class ProviderRateLimitFeedbackTest {

    private static final Instant NOW = Instant.parse("2026-12-30T17:00:00Z");

    @Test
    void parsesRetryAfterSecondsAndHttpDate() {
        assertEquals(2L, ProviderRateLimitFeedback.retryAfterMillis(
                headers(Map.of("retry-after", List.of("0.002"))), NOW));
        assertEquals(10_000L, ProviderRateLimitFeedback.retryAfterMillis(
                headers(Map.of("retry-after", List.of("Wed, 30 Dec 2026 17:00:10 GMT"))), NOW));
    }

    @Test
    void parsesProviderResetDurationsAndChoosesLongestHint() {
        assertEquals(1_250L, ProviderRateLimitFeedback.retryAfterMillis(headers(Map.of(
                "retry-after-ms", List.of("1250"),
                "x-ratelimit-reset-requests", List.of("1s"))), NOW));
        assertEquals(360_000L, ProviderRateLimitFeedback.retryAfterMillis(headers(Map.of(
                "x-ratelimit-reset-requests", List.of("1s"),
                "x-ratelimit-reset-tokens", List.of("6m0s"))), NOW));
        assertEquals(3_000L, ProviderRateLimitFeedback.retryAfterMillis(headers(Map.of(
                "anthropic-ratelimit-requests-reset", List.of("2026-12-30T17:00:03Z"))), NOW));
    }

    @Test
    void ignoresMalformedHints() {
        assertNull(ProviderRateLimitFeedback.retryAfterMillis(
                headers(Map.of("retry-after", List.of("not-a-delay"))), NOW));
        assertNull(ProviderRateLimitFeedback.retryAfterMillis(
                headers(Map.of("retry-after", List.of("+999999999-12-31T23:59:59Z"))), NOW));
    }

    private static HttpHeaders headers(Map<String, List<String>> values) {
        return HttpHeaders.of(values, (name, value) -> true);
    }
}
