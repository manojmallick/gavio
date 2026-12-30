package io.gavio.providers;

import java.net.http.HttpHeaders;
import java.time.Duration;
import java.time.Instant;
import java.time.ZonedDateTime;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import java.util.List;
import java.util.Locale;
import java.util.Optional;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Parses common rate-limit timing headers without retaining the header values. */
public final class ProviderRateLimitFeedback {

    private static final List<String> RESET_HEADERS = List.of(
            "x-ratelimit-reset-requests",
            "x-ratelimit-reset-tokens",
            "x-ratelimit-reset",
            "ratelimit-reset",
            "anthropic-ratelimit-requests-reset",
            "anthropic-ratelimit-tokens-reset");
    private static final Pattern DURATION_TOKEN = Pattern.compile("(\\d+(?:\\.\\d+)?)\\s*(ms|s|m|h|d)",
            Pattern.CASE_INSENSITIVE);

    private ProviderRateLimitFeedback() {}

    /** Return the longest valid retry/reset hint, in milliseconds. */
    public static Long retryAfterMillis(HttpHeaders headers) {
        return retryAfterMillis(headers, Instant.now());
    }

    /** Deterministic overload for tests and callers with an injected clock. */
    public static Long retryAfterMillis(HttpHeaders headers, Instant now) {
        if (headers == null || now == null) return null;
        long longest = -1;

        Optional<String> retryAfterMs = headers.firstValue("retry-after-ms");
        if (retryAfterMs.isPresent()) {
            Long parsed = nonNegativeMillis(retryAfterMs.get());
            if (parsed != null) longest = Math.max(longest, parsed);
        }
        Optional<String> retryAfter = headers.firstValue("retry-after");
        if (retryAfter.isPresent()) {
            Long parsed = parseRetryAfter(retryAfter.get(), now);
            if (parsed != null) longest = Math.max(longest, parsed);
        }
        for (String name : RESET_HEADERS) {
            Optional<String> value = headers.firstValue(name);
            if (value.isPresent()) {
                Long parsed = parseReset(value.get(), now);
                if (parsed != null) longest = Math.max(longest, parsed);
            }
        }
        return longest < 0 ? null : longest;
    }

    private static Long parseRetryAfter(String value, Instant now) {
        String trimmed = value == null ? "" : value.trim();
        Long seconds = nonNegativeMillis(trimmed, 1_000.0);
        if (seconds != null) return seconds;
        return parseDate(trimmed, now);
    }

    private static Long parseReset(String value, Instant now) {
        String trimmed = value == null ? "" : value.trim();
        if (trimmed.isEmpty()) return null;
        try {
            double numeric = Double.parseDouble(trimmed);
            if (!Double.isFinite(numeric) || numeric < 0) return null;
            double targetMs = numeric >= 1_000_000_000_000.0
                    ? numeric
                    : numeric >= 1_000_000_000.0
                            ? numeric * 1_000.0
                            : now.toEpochMilli() + numeric * 1_000.0;
            return boundedDelay(targetMs - now.toEpochMilli());
        } catch (NumberFormatException ignored) {
            // Continue with duration and date formats.
        }

        Matcher matcher = DURATION_TOKEN.matcher(trimmed);
        int consumed = 0;
        double total = 0;
        while (matcher.find()) {
            if (!trimmed.substring(consumed, matcher.start()).isBlank()) return null;
            double amount = Double.parseDouble(matcher.group(1));
            double multiplier = switch (matcher.group(2).toLowerCase(Locale.ROOT)) {
                case "ms" -> 1.0;
                case "s" -> 1_000.0;
                case "m" -> 60_000.0;
                case "h" -> 3_600_000.0;
                case "d" -> 86_400_000.0;
                default -> 0.0;
            };
            total += amount * multiplier;
            consumed = matcher.end();
        }
        if (consumed == trimmed.length() && consumed > 0) return boundedDelay(total);
        return parseDate(trimmed, now);
    }

    private static Long nonNegativeMillis(String value) {
        return nonNegativeMillis(value, 1.0);
    }

    private static Long nonNegativeMillis(String value, double multiplier) {
        try {
            double numeric = Double.parseDouble(value.trim());
            if (!Double.isFinite(numeric) || numeric < 0) return null;
            return boundedDelay(numeric * multiplier);
        } catch (NumberFormatException ignored) {
            return null;
        }
    }

    private static Long parseDate(String value, Instant now) {
        try {
            Instant target = Instant.parse(value);
            return boundedDelay(Duration.between(now, target).toMillis());
        } catch (DateTimeParseException | ArithmeticException ignored) {
            try {
                Instant target = ZonedDateTime.parse(value, DateTimeFormatter.RFC_1123_DATE_TIME).toInstant();
                return boundedDelay(Duration.between(now, target).toMillis());
            } catch (DateTimeParseException | ArithmeticException ignoredAgain) {
                return null;
            }
        }
    }

    private static Long boundedDelay(double value) {
        if (!Double.isFinite(value) || value > Long.MAX_VALUE) return null;
        return Math.max(0L, (long) Math.ceil(value));
    }
}
